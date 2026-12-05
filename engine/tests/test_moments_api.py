import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore

from .analysis_fakes import FakeTranscriber, speechy, tone
from .conftest import TOKEN
from .test_analysis_pipeline import Holder, cfg_dir, client_for, make_ready_project, wait_task  # noqa: F401


@pytest.fixture
def analysed(projects_dir, cfg_dir, tmp_path):  # noqa: F811
    """Project with a laughter+chat event at ~60 s, analysed with fake engines, plus a real 120 s video."""
    audio = np.concatenate([speechy(60), tone(3, amp=0.9), speechy(57)])
    chat = {"comments": [{"t": t + 0.5, "user": "u", "text": "hi", "emotes": []} for t in range(0, 120, 2)]}
    chat["comments"] += [{"t": 59 + i * 0.1, "user": "u", "text": "KEKW", "emotes": ["KEKW"]} for i in range(80)]
    pid = make_ready_project(projects_dir, audio, chat)
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not installed")
    video = tmp_path / "v.mp4"
    subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10",
                    "-t", "120", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True, creationflags=NO_WINDOW)
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    p.paths.video = str(video)
    p.metadata.duration_s = 120
    store.save(p)
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        assert c.get(f"/projects/{pid}/moments").json()["ready"] is False
        updates = wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        assert updates[-1]["status"] == "done", updates[-1]
        yield c, pid, holder


def test_moments_listed_with_reasons(analysed):
    c, pid, _ = analysed
    body = c.get(f"/projects/{pid}/moments").json()
    assert body["ready"] and body["has_chat"]
    top = body["moments"][0]
    assert top["category"] == "funny"
    assert top["start"] <= 60 <= top["end"]
    assert 15 <= top["end"] - top["start"] <= 90
    assert top["score"] >= 40
    assert any(r["label"].startswith("Чат ×") for r in top["reasons"])
    assert top["title"].startswith("«")
    assert top["selected"] is False and top["vote"] == 0


def test_select_vote_trim_and_persist(analysed, projects_dir):
    c, pid, _ = analysed
    m = c.get(f"/projects/{pid}/moments").json()["moments"][0]
    r = c.patch(f"/projects/{pid}/moments/{m['id']}", json={"selected": True, "vote": 1})
    assert r.status_code == 200 and r.json()["selected"] and r.json()["vote"] == 1
    r = c.patch(f"/projects/{pid}/moments/{m['id']}", json={"start": m["start"] + 2, "end": m["end"] - 1})
    moved = r.json()
    assert moved["edited"] and moved["start"] == pytest.approx(m["start"] + 2)
    assert moved["auto_start"] == m["start"]
    assert c.patch(f"/projects/{pid}/moments/{m['id']}", json={"start": 50, "end": 49}).json()["code"] == "invalid_bounds"
    saved = json.loads((projects_dir / pid / "project.json").read_text(encoding="utf-8"))
    assert saved["moment_edits"][m["id"]]["selected"] is True
    reset = c.patch(f"/projects/{pid}/moments/{m['id']}", json={"reset_bounds": True}).json()
    assert reset["start"] == m["start"] and not reset["edited"] and reset["selected"]
    assert c.patch(f"/projects/{pid}/moments/nope", json={"selected": True}).status_code == 404


def test_rescore_without_retranscribing_keeps_edits(analysed):
    c, pid, holder = analysed
    before = c.get(f"/projects/{pid}/moments").json()["moments"][0]
    c.patch(f"/projects/{pid}/moments/{before['id']}", json={"selected": True, "vote": -1})
    calls = len(holder.tr.calls)
    after = c.post(f"/projects/{pid}/moments/rescore", json={"weights": {"funny": {"laugh": 50}}}).json()
    assert len(holder.tr.calls) == calls
    top = after["moments"][0]
    assert top["score"] > before["score"]
    assert top["selected"] and top["vote"] == -1  # edit survived
    status = c.get(f"/projects/{pid}").json()
    assert status["scoring_overrides"] == {"funny": {"laugh": 50.0}}
    back = c.post(f"/projects/{pid}/moments/rescore", json={"reset": True}).json()
    assert back["moments"][0]["score"] == before["score"]
    assert c.post(f"/projects/{pid}/moments/rescore", json={"weights": {"epic": {"x": 1}}}).json()["code"] == "invalid_weights"


def test_category_override_persists_and_survives_rescore(analysed):
    c, pid, _ = analysed
    m = c.get(f"/projects/{pid}/moments").json()["moments"][0]
    other = next(cat for cat in ("funny", "rage", "sad") if cat != m["category"])
    r = c.patch(f"/projects/{pid}/moments/{m['id']}", json={"category": other}).json()
    assert r["category"] == other and r["auto_category"] == m["category"]
    c.post(f"/projects/{pid}/moments/rescore", json={"weights": {"funny": {"laugh": 50}}})
    moved = next(x for x in c.get(f"/projects/{pid}/moments").json()["moments"] if x["auto_category"] == m["category"]
                 and x["category"] == other)
    assert moved  # the override followed the moment
    back = c.patch(f"/projects/{pid}/moments/{moved['id']}", json={"category": m["category"]}).json()
    assert back["category"] == m["category"]
    saved = c.get(f"/projects/{pid}").json()["moment_edits"][moved["id"]]
    assert saved["category"] is None  # picking the detected category clears the override


def test_moment_thumbnail(analysed, projects_dir):
    c, pid, _ = analysed
    m = c.get(f"/projects/{pid}/moments").json()["moments"][0]
    r = c.get(f"/projects/{pid}/moments/{m['id']}/thumb")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert (projects_dir / pid / "analysis" / "thumbs" / f"{m['id']}.jpg").is_file()


def test_models_catalog(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STREAMCUT_MODELS_DIR", str(tmp_path / "models"))
    body = client.get("/models").json()
    ids = {m["id"]: m for m in body}
    assert {"whisper-small", "whisper-medium", "yamnet", "sentiment"} <= ids.keys()
    assert ids["whisper-medium"]["installed"] is False
    assert ids["whisper-medium"]["approx_bytes"] > 1_000_000_000
    assert client.post("/models/nope/download").status_code == 404
