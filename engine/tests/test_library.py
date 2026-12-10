"""Clip library index: synthetic projects (scoring + transcript written by hand), no analysis run."""

import json
import time
from pathlib import Path

import pytest

from streamcut_engine.analysis.cache import StepStore
from streamcut_engine.detect.moments import MomentService
from streamcut_engine.library.index import LibraryIndex, fts_query
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import (
    LibraryQuery,
    MomentEdit,
    Platform,
    ProjectMetadata,
    ProjectSource,
    SourceKind,
)


def moment(mid: str, start: float, end: float, title: str, category: str, score: float) -> dict:
    return {"id": mid, "start": start, "end": end, "peak": start + 1, "score": score, "category": category,
            "scores": {}, "reasons": [], "tags": [], "title": title}


def words(*items: tuple[float, str]) -> list[dict]:
    return [{"s": s, "e": s + 0.4, "w": w, "p": 0.9} for s, w in items]


def make(store: ProjectStore, name: str, channel: str, published: float, moments: list[dict], segments: list[dict]):
    p = store.create(name, ProjectSource(kind=SourceKind.url, platform=Platform.twitch, video_id=name),
                     ProjectMetadata(title=name, channel=channel, published_at=published, category="Elden Ring"))
    StepStore(Path(p.dir)).save("scoring", "fp", {"moments": moments, "has_chat": False})
    StepStore(Path(p.dir)).save("transcribe", "fp", {"segments": segments, "language": "ru"})
    return store.load(p.id)


@pytest.fixture
def lib(projects_dir, tmp_path):
    store = ProjectStore(projects_dir)
    index = LibraryIndex(store, MomentService(store), path=tmp_path / "lib.db")
    week = 7 * 86400
    a = make(store, "a", "Streamer", 1_800_000_000, [
        moment("funny-1", 10, 30, "Смешной провал с боссом", "funny", 80),
        moment("rage-2", 100, 130, "Бросил геймпад", "rage", 60),
    ], [
        {"s": 10, "e": 30, "text": "", "words": words((11, "ну"), (12, "это"), (13, "просто"), (14, "смешно"))},
        {"s": 100, "e": 130, "text": "", "words": words((101, "да"), (102, "как"), (103, "так"))},
    ])
    b = make(store, "b", "Other", 1_800_000_000 - 2 * week, [
        moment("sad-1", 5, 25, "Проиграл финал", "sad", 70),
    ], [{"s": 5, "e": 25, "text": "", "words": words((6, "обидно"), (7, "очень"))}])
    return store, index, a, b


def test_fts_query_prefix_and_sanitizing():
    assert fts_query('смеш "босс') == '"смеш"* "босс"*'
    assert fts_query("  ,.!  ") is None


def test_search_by_spoken_text_with_snippet(lib):
    _, index, a, _ = lib
    page = index.search(LibraryQuery(q="смешн"))
    assert [(i.project_id, i.moment_id) for i in page.items] == [(a.id, "funny-1")]
    assert "[[смешно]]" in page.items[0].snippet
    assert page.items[0].streamer == "Streamer" and page.items[0].game == "Elden Ring"
    # the title is searched too
    assert [i.moment_id for i in index.search(LibraryQuery(q="геймпад")).items] == ["rage-2"]


def test_filters_facets_and_sort(lib):
    _, index, _, b = lib
    page = index.search(LibraryQuery(sort="score"))
    assert [i.moment_id for i in page.items] == ["funny-1", "sad-1", "rage-2"]
    assert {f.value: f.count for f in page.streamers} == {"Streamer": 2, "Other": 1}
    assert {f.value: f.count for f in page.categories} == {"funny": 1, "rage": 1, "sad": 1}
    only = index.search(LibraryQuery(streamer="other"))
    assert [i.project_id for i in only.items] == [b.id]
    # a streamer filter keeps every streamer in its own facet (to switch), narrows the others
    assert {f.value for f in only.streamers} == {"Streamer", "Other"}
    assert {f.value for f in only.categories} == {"sad"}
    recent = index.search(LibraryQuery(date_from=1_800_000_000 - 86400))
    assert {i.moment_id for i in recent.items} == {"funny-1", "rage-2"}
    by_date = index.search(LibraryQuery(sort="date"))
    assert [i.moment_id for i in by_date.items][-1] == "sad-1"
    assert index.search(LibraryQuery(category="rage")).total == 1
    assert index.search(LibraryQuery(limit=1, offset=1, sort="score")).items[0].moment_id == "sad-1"


def test_updates_after_edits_exports_and_deletion(lib):
    store, index, a, b = lib
    assert index.search(LibraryQuery(selected=True)).total == 0
    p = store.load(a.id)
    p.moment_edits["rage-2"] = MomentEdit(selected=True, start=105)
    time.sleep(0.01)
    store.save(p)
    file = Path(p.dir) / "out.mp4"
    file.write_bytes(b"x")
    (Path(p.dir) / "export.json").write_text(json.dumps({"jobs": [
        {"moment_id": "rage-2", "status": "done", "file": str(file)},
        {"moment_id": "funny-1", "status": "done", "file": str(Path(p.dir) / "gone.mp4")},
    ]}), encoding="utf-8")
    index.sync(force=True)
    sel = index.search(LibraryQuery(selected=True))
    assert [(i.moment_id, i.start) for i in sel.items] == [("rage-2", 105)]
    assert [i.exported_file for i in index.search(LibraryQuery(exported=True)).items] == [str(file)]
    # a deleted project leaves the library
    import shutil

    shutil.rmtree(b.dir)
    index.sync(force=True)
    assert {i.project_id for i in index.search(LibraryQuery()).items} == {a.id}


def test_unchanged_projects_are_not_reread(lib, monkeypatch):
    _, index, _, _ = lib
    assert index.sync(force=False) == 2
    assert index.sync(force=True) == 2  # force re-reads everything
    index._synced_at = 0
    assert index.sync() == 0


def test_rebuild_and_schema_reset(lib, tmp_path):
    store, index, _, _ = lib
    index.search(LibraryQuery())
    assert index.rebuild() == 2
    again = LibraryIndex(store, MomentService(store), path=tmp_path / "lib.db")
    assert again.search(LibraryQuery()).total == 3


def test_library_api(client, projects_dir):
    store = ProjectStore(projects_dir)
    make(store, "x", "S", 1_800_000_000, [moment("funny-9", 1, 20, "Привет", "funny", 50)],
         [{"s": 1, "e": 20, "text": "", "words": words((2, "привет"))}])
    body = client.get("/library", params={"q": "прив", "sort": "score"}).json()
    assert body["total"] == 1 and body["items"][0]["moment_id"] == "funny-9"
    assert client.post("/library/rebuild").json()["total"] == 1
    assert client.get("/library", params={"limit": 0}).status_code == 422
