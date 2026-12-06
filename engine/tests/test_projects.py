import json
from collections import namedtuple

import pytest

from streamcut_engine import storage
from streamcut_engine.errors import EngineError
from streamcut_engine.projects import ProjectStore, sanitize_name
from streamcut_engine.schemas import ProjectMetadata, ProjectSource, ProjectStatus, SourceKind


def _create(store: ProjectStore, name: str = "Мой стрим"):
    return store.create(
        name,
        ProjectSource(kind=SourceKind.url, url="https://youtu.be/dQw4w9WgXcQ"),
        ProjectMetadata(title=name, duration_s=60),
    )


def test_create_writes_project_json(tmp_path):
    store = ProjectStore(tmp_path / "проекты")
    project = _create(store)
    file = tmp_path / "проекты" / "Мой стрим" / "project.json"
    assert file.is_file()
    data = json.loads(file.read_text(encoding="utf-8"))
    assert data["id"] == "Мой стрим"
    assert data["status"] == "created"
    assert data["source"]["url"] == "https://youtu.be/dQw4w9WgXcQ"
    assert data["metadata"]["duration_s"] == 60
    assert data["paths"] == {"video": None, "audio": None, "chat": None, "poster": None, "preview": None}
    assert "dir" not in data  # derived on load, so the folder can be moved
    assert project.dir == str(file.parent)


def test_duplicate_names_get_suffix(tmp_path):
    store = ProjectStore(tmp_path)
    assert _create(store, "Stream").id == "Stream"
    assert _create(store, "Stream").id == "Stream (2)"
    assert _create(store, "Stream").id == "Stream (3)"


def test_save_load_roundtrip_and_list_order(tmp_path):
    store = ProjectStore(tmp_path)
    a = _create(store, "A")
    _create(store, "B")
    a.status = ProjectStatus.ready
    a.paths.audio = "audio.wav"
    store.save(a)  # touches updated_at -> A becomes the most recent
    loaded = store.load("A")
    assert loaded.status == ProjectStatus.ready
    assert store.resolve(loaded, loaded.paths.audio) == tmp_path / "A" / "audio.wav"
    assert [p.id for p in store.list()] == ["A", "B"]


def test_list_skips_corrupted_projects(tmp_path):
    store = ProjectStore(tmp_path)
    _create(store, "Good")
    (tmp_path / "Broken").mkdir()
    (tmp_path / "Broken" / "project.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "NotAProject").mkdir()
    assert [p.id for p in store.list()] == ["Good"]


def test_mark_interrupted(tmp_path):
    store = ProjectStore(tmp_path)
    p = _create(store)
    p.status = ProjectStatus.downloading
    p.task_id = "abc"
    store.save(p)
    assert store.mark_interrupted() == 1
    loaded = store.load(p.id)
    assert loaded.status == ProjectStatus.interrupted
    assert loaded.task_id is None
    assert store.interrupted_sources == [p.id]


def test_mark_interrupted_lists_work_oldest_first(tmp_path):
    from streamcut_engine.schemas import AnalysisState, ProjectAnalysis

    store = ProjectStore(tmp_path)
    for name, started in (("B", 200.0), ("A", 100.0), ("C", 300.0)):
        p = _create(store, name)
        p.analysis = ProjectAnalysis(status=AnalysisState.running, started_at=started)
        store.save(p)
    assert store.mark_interrupted() == 3
    assert store.interrupted_analyses == ["A", "B", "C"]


@pytest.mark.parametrize("bad", ["..", ".", "", "a/b", "a\\b", "../etc"])
def test_rejects_path_traversal_ids(tmp_path, bad):
    with pytest.raises(EngineError) as e:
        ProjectStore(tmp_path).load(bad)
    assert e.value.code == "project_not_found"


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("Стрим: лучшее | часть 2?", "Стрим лучшее часть 2"),
        ('a<b>c"d*e', "a b c d e"),
        ("  trailing dots...  ", "trailing dots"),
        ("CON", "CON_"),
        ("???", "project"),
        ("x" * 200, "x" * 80),
    ],
)
def test_sanitize_name(raw, safe):
    assert sanitize_name(raw) == safe


# --- disk space -----------------------------------------------------------------

Usage = namedtuple("Usage", "total used free")


def test_free_space_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: Usage(0, 0, 10 * 1024**3))
    storage.ensure_free_space(tmp_path / "not" / "created" / "yet", 1024**3)


def test_free_space_insufficient(tmp_path, monkeypatch):
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: Usage(0, 0, 500 * 1024**2))
    with pytest.raises(EngineError) as e:
        storage.ensure_free_space(tmp_path, 1024**3)
    assert e.value.code == "disk_full"
    assert e.value.status_code == 507
    assert e.value.params["free_bytes"] == 500 * 1024**2
    assert e.value.params["need_bytes"] > 1024**3


def test_free_space_margin_applies_to_small_files(tmp_path, monkeypatch):
    # 100 MB free is not enough even for a 1 MB file: we keep a safety margin.
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: Usage(0, 0, 100 * 1024**2))
    with pytest.raises(EngineError):
        storage.ensure_free_space(tmp_path, 1024**2)


def test_free_space_real_disk(tmp_path):
    assert storage.free_bytes(tmp_path) > 0
