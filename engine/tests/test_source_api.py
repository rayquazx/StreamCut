import json
import wave
from collections import namedtuple
from pathlib import Path

from streamcut_engine import storage

from .conftest import TOKEN

TERMINAL = ("done", "failed", "cancelled")


def _wait_task(ws, task_id):
    updates = []
    while True:
        msg = json.loads(ws.receive_text())
        if msg["type"] == "task" and msg["task"]["id"] == task_id:
            updates.append(msg["task"])
            if msg["task"]["status"] in TERMINAL:
                return updates


def test_import_file_end_to_end(client, sample_video, projects_dir):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()  # hello
        r = client.post("/projects/from-file", json={"path": str(sample_video)})
        assert r.status_code == 200, r.text
        body = r.json()
        project, task = body["project"], body["task"]
        assert task["kind"] == "import"
        assert task["ref"] == project["id"]
        assert project["status"] == "processing"
        assert project["metadata"]["width"] == 320
        assert project["paths"]["video"] == str(sample_video.resolve())  # not copied

        updates = _wait_task(ws, task["id"])
    assert updates[-1]["status"] == "done", updates[-1]
    assert {"audio", "poster"} <= {u["stage"] for u in updates}

    folder = projects_dir / project["id"]
    assert not list(folder.glob("*.mp4"))  # the source was not copied
    with wave.open(str(folder / "audio.wav")) as w:
        assert (w.getframerate(), w.getnchannels()) == (16000, 1)
    assert (folder / "cache" / "poster.jpg").is_file()

    saved = client.get(f"/projects/{project['id']}").json()
    assert saved["status"] == "ready"
    assert saved["paths"]["audio"] == "audio.wav"
    assert saved["task_id"] is None

    listed = client.get("/projects").json()
    assert [p["id"] for p in listed] == [project["id"]]

    poster = client.get(f"/projects/{project['id']}/poster")
    assert poster.status_code == 200
    assert poster.headers["content-type"] == "image/jpeg"


def test_poster_accepts_query_token(projects_dir, sample_video):
    from fastapi.testclient import TestClient

    from streamcut_engine.main import create_app

    with TestClient(create_app(token=TOKEN, projects_dir=projects_dir)) as c:
        assert c.get("/projects/x/poster").status_code == 401
        assert c.get(f"/projects/x/poster?token={TOKEN}").json()["code"] == "project_not_found"


def test_import_rejects_unsupported_extension(client, tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("hi")
    r = client.post("/projects/from-file", json={"path": str(f)})
    assert r.status_code == 400
    assert r.json()["code"] == "unsupported_format"


def test_import_missing_file(client, tmp_path):
    r = client.post("/projects/from-file", json={"path": str(tmp_path / "gone.mp4")})
    assert r.status_code == 404
    assert r.json()["code"] == "file_not_found"


def test_import_video_without_audio(client, silent_video, projects_dir):
    r = client.post("/projects/from-file", json={"path": str(silent_video)})
    assert r.status_code == 422
    assert r.json()["code"] == "no_audio_stream"
    assert not projects_dir.exists() or not any(projects_dir.iterdir())


def test_import_checks_disk_space_first(client, sample_video, monkeypatch, projects_dir):
    usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: usage(0, 0, 1024))
    r = client.post("/projects/from-file", json={"path": str(sample_video)})
    assert r.status_code == 507
    body = r.json()
    assert body["code"] == "disk_full"
    assert body["params"]["free_bytes"] == 1024
    assert not projects_dir.exists() or not any(projects_dir.iterdir())


def test_retry_reprocesses_project(client, sample_video):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        first = client.post("/projects/from-file", json={"path": str(sample_video)}).json()
        _wait_task(ws, first["task"]["id"])
        again = client.post(f"/projects/{first['project']['id']}/retry")
        assert again.status_code == 200
        updates = _wait_task(ws, again.json()["task"]["id"])
    assert updates[-1]["status"] == "done"


def test_probe_rejects_invalid_and_live_links(client):
    for url, code in [
        ("https://vimeo.com/123", "unsupported_platform"),
        ("hello world", "unsupported_platform"),
        ("https://www.youtube.com/feed/trending", "invalid_url"),
        ("https://player.twitch.tv/?channel=somechannel", "live_not_supported"),
        ("https://www.twitch.tv/somechannel", "channel_link"),
    ]:
        r = client.post("/source/probe", json={"url": url})
        assert r.status_code == 400, url
        assert r.json()["code"] == code, url


def test_unknown_project(client):
    r = client.get("/projects/nope")
    assert r.status_code == 404
    assert r.json()["code"] == "project_not_found"


def test_tools_status(client, projects_dir):
    body = client.get("/tools").json()
    assert body["ytdlp"]["available"] is True
    assert body["ytdlp"]["version"]
    assert body["projects_dir"] == str(projects_dir)
    assert body["ffmpeg"]["available"] is True
    assert Path(body["ffmpeg"]["path"]).is_file()


def test_interrupted_sources_resume_on_start(projects_dir, sample_video, tmp_path):
    """Closed mid-import: restarted by itself; a source that cannot resume stays interrupted for a manual retry."""
    import time

    from fastapi.testclient import TestClient

    from streamcut_engine.main import create_app
    from streamcut_engine.projects import ProjectStore
    from streamcut_engine.schemas import ProjectMetadata, ProjectSource, ProjectStatus, SourceKind

    store = ProjectStore(projects_dir)
    for name, path in (("Gone", tmp_path / "missing.mp4"), ("Here", sample_video)):
        p = store.create(name, ProjectSource(kind=SourceKind.file, file_path=str(path)), ProjectMetadata(title=name))
        p.paths.video = str(path)
        p.status = ProjectStatus.processing
        store.save(p)
    with TestClient(create_app(token=TOKEN, projects_dir=projects_dir), headers={"X-Engine-Token": TOKEN}) as c:
        assert c.get("/projects/Gone").json()["status"] == "interrupted"
        deadline = time.time() + 60
        while c.get("/projects/Here").json()["status"] != "ready":
            assert time.time() < deadline, c.get("/projects/Here").json()
            time.sleep(0.2)
