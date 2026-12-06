import json
import os
import shutil
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from streamcut_engine.analysis.config import config_dir
from streamcut_engine.main import create_app
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import ProjectMetadata, ProjectSource, ProjectStatus, SourceKind

from .analysis_fakes import FakeTranscriber, fake_engines, silence, speechy, tone, write_wav
from .conftest import TOKEN

TERMINAL = ("done", "failed", "cancelled")


@pytest.fixture
def cfg_dir(tmp_path, monkeypatch):
    """Copy of engine/config with short transcription chunks."""
    dst = tmp_path / "config"
    shutil.copytree(config_dir(), dst)
    text = (dst / "analysis.yaml").read_text(encoding="utf-8")
    text = text.replace("chunk_s: 600", "chunk_s: 20").replace("chunk_search_s: 20", "chunk_search_s: 4")
    (dst / "analysis.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("STREAMCUT_CONFIG_DIR", str(dst))
    return dst


def make_ready_project(projects_dir: Path, audio: np.ndarray, chat: dict | None = None) -> str:
    store = ProjectStore(projects_dir)
    p = store.create("Стрим", ProjectSource(kind=SourceKind.file), ProjectMetadata(title="Стрим"))
    write_wav(Path(p.dir) / "audio.wav", audio)
    p.paths.audio = "audio.wav"
    if chat is not None:
        (Path(p.dir) / "chat.json").write_text(json.dumps(chat), encoding="utf-8")
        p.paths.chat = "chat.json"
    p.status = ProjectStatus.ready
    store.save(p)
    return p.id


class Holder:
    def __init__(self, tr):
        self.tr = tr

    def factory(self):
        return fake_engines(self.tr)


def client_for(projects_dir, holder):
    return TestClient(create_app(token=TOKEN, projects_dir=projects_dir, analysis_engines=holder.factory),
                      headers={"X-Engine-Token": TOKEN})


def wait_task(ws, task_id, on_update=None):
    updates = []
    while True:
        msg = json.loads(ws.receive_text())
        if msg["type"] == "task" and msg["task"]["id"] == task_id:
            updates.append(msg["task"])
            if on_update:
                on_update(msg["task"])
            if msg["task"]["status"] in TERMINAL:
                return updates


def test_full_analysis_then_cached(projects_dir, cfg_dir):
    audio = np.concatenate([speechy(30), tone(2, amp=0.9), speechy(30)])
    chat = {"comments": [{"t": 31.0 + i * 0.1, "user": "u", "text": "KEKW", "emotes": ["KEKW"]} for i in range(30)]}
    pid = make_ready_project(projects_dir, audio, chat)
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/analysis", json={}).json()
        assert task["kind"] == "analysis" and task["ref"] == pid
        updates = wait_task(ws, task["id"])
        assert updates[-1]["status"] == "done", updates[-1]
        stages = [u["stage"] for u in updates if u["stage"]]
        assert stages[0] == "transcribe" and stages.index("transcribe") < stages.index("timeline")
        order = ["transcribe", "audio", "text", "chat", "timeline", "classify", "scoring"]
        seen = [order.index(st) for st in stages if st in order]
        assert seen == sorted(seen)  # the reported stage only moves forward
        progress = [u["progress"] for u in updates]
        assert progress == sorted(progress)

        status = c.get(f"/projects/{pid}/analysis").json()
        assert all(s["done"] for s in status["steps"])
        assert status["analysis"]["status"] == "done"
        assert status["analysis"]["language"] == "ru"
        assert set(status["analysis"]["timings"]) >= {"transcribe", "audio", "text", "chat", "timeline"}
        perf = status["analysis"]["perf"]
        assert perf["media_s"] == pytest.approx(62, abs=0.5) and perf["total_s"] > 0
        assert perf["peak_rss_mb"] > 10 and perf["model"] == "small"
        assert set(perf["steps"]) >= {"transcribe", "audio", "text", "chat", "timeline", "scoring"}
        assert perf["steps"]["transcribe"]["device"] == "cpu"
        assert perf["steps"]["classify"]["device"] == "rules"
        assert all(s["rtf"] is None or s["rtf"] > 0 for s in perf["steps"].values())

        folder = projects_dir / pid / "analysis"
        timeline = json.loads((folder / "timeline.json").read_text(encoding="utf-8"))
        cols = timeline["columns"]
        assert timeline["seconds"] == 62
        assert {"loud_rel", "laugh", "kw_profanity", "chat_ratio", "emote_funny", "speech_rate"} <= cols.keys()
        assert cols["laugh"][30] > 0.9
        assert cols["emote_funny"][32] > 0
        assert max(cols["kw_funny"]) >= 1  # "смешно" ~ смешн*
        assert not (folder / "transcript.partial.jsonl").exists()

        # Second run: nothing is recomputed.
        calls = len(holder.tr.calls)
        task2 = c.post(f"/projects/{pid}/analysis", json={}).json()
        updates2 = wait_task(ws, task2["id"])
        assert updates2[-1]["status"] == "done"
        assert len(holder.tr.calls) == calls
        assert not {u["stage"] for u in updates2} - {None}


def test_lexicon_change_reruns_only_text_and_timeline(projects_dir, cfg_dir):
    pid = make_ready_project(projects_dir, speechy(20))
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        folder = projects_dir / pid / "analysis"
        mtimes = {p.name: p.stat().st_mtime_ns for p in folder.glob("*.json")}
        with (cfg_dir / "lexicons" / "ru" / "funny.txt").open("a", encoding="utf-8") as fh:
            fh.write("смешно*\n")
        time.sleep(0.05)
        updates = wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        assert {u["stage"] for u in updates if u["stage"]} == {"text", "timeline", "classify", "scoring"}
        changed = {p.name for p in folder.glob("*.json") if p.stat().st_mtime_ns != mtimes.get(p.name)}
        assert changed == {"text.json", "timeline.json", "classify.json", "scoring.json"}
        timeline = json.loads((folder / "timeline.json").read_text(encoding="utf-8"))
        assert max(timeline["columns"]["kw_funny"]) >= 1


def test_cancel_mid_transcription_then_resume(projects_dir, cfg_dir):
    pid = make_ready_project(projects_dir, np.concatenate([speechy(25), silence(1), speechy(25), silence(1), speechy(25)]))
    blocking = FakeTranscriber(block_after_calls=1)
    holder = Holder(blocking)
    partial = projects_dir / pid / "analysis" / "transcript.partial.jsonl"
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/analysis", json={}).json()

        def cancel_when_chunk_saved(t):
            if t["status"] == "running" and partial.is_file() and len(partial.read_text(encoding="utf-8").splitlines()) >= 2:
                c.post(f"/tasks/{task['id']}/cancel")

        updates = wait_task(ws, task["id"], cancel_when_chunk_saved)
        assert updates[-1]["status"] == "cancelled"
        lines = partial.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2  # header + first chunk
        first_end = json.loads(lines[1])["end"]
        assert 16 <= first_end <= 20
        assert c.get(f"/projects/{pid}/analysis").json()["analysis"]["status"] == "cancelled"

        holder.tr = FakeTranscriber()
        updates = wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        assert updates[-1]["status"] == "done"
        transcribed = sum(n for n, _ in holder.tr.calls) / 16000
        assert transcribed == pytest.approx(77 - first_end, abs=0.1)  # only the rest
        transcript = json.loads((projects_dir / pid / "analysis" / "transcribe.json").read_text(encoding="utf-8"))
        starts = [s["s"] for s in transcript["segments"]]
        assert starts == sorted(starts) and len(starts) == len(set(starts))
        assert starts[-1] > 60
        assert not partial.exists()


def test_audio_and_chat_finish_while_transcription_runs(projects_dir, cfg_dir):
    chat = {"comments": [{"t": 10.0 + i * 0.1, "user": "u", "text": "KEKW", "emotes": ["KEKW"]} for i in range(20)]}
    pid = make_ready_project(projects_dir, speechy(30), chat)
    gate = threading.Event()
    holder = Holder(FakeTranscriber(gate=gate, block_after_calls=0))  # holds the first chunk until released
    folder = projects_dir / pid / "analysis"
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/analysis", json={}).json()
        released = []

        def release_when_side_steps_done(t):
            if not released and (folder / "audio.json").is_file() and (folder / "chat.json").is_file():
                assert not (folder / "transcribe.json").exists()  # transcription is still blocked
                released.append(True)
                gate.set()

        updates = wait_task(ws, task["id"], release_when_side_steps_done)
        assert released, "audio/chat did not finish while transcription was blocked"
        assert updates[-1]["status"] == "done"
        perf = c.get(f"/projects/{pid}/analysis").json()["analysis"]["perf"]
        assert perf["steps"]["transcribe"]["seconds"] >= perf["steps"]["audio"]["seconds"]


def test_failure_in_one_branch_stops_the_others(projects_dir, cfg_dir):
    pid = make_ready_project(projects_dir, speechy(30))
    holder = Holder(FakeTranscriber(block_after_calls=0))  # would block forever without a cancel

    def broken_chat(*args, **kwargs):
        raise RuntimeError("chat exploded")

    import streamcut_engine.analysis.pipeline as pipeline_mod
    original = pipeline_mod.analyze_chat
    pipeline_mod.analyze_chat = broken_chat
    try:
        with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
            ws.receive_text()
            updates = wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
            assert updates[-1]["status"] == "failed"
            a = c.get(f"/projects/{pid}/analysis").json()["analysis"]
            assert a["status"] == "failed" and "chat exploded" in a["error"]["message"]
    finally:
        pipeline_mod.analyze_chat = original


def test_caches_written_before_content_signatures_stay_valid(projects_dir, cfg_dir):
    """Projects analysed by older versions carry size+mtime fingerprints: they must not be re-analysed."""
    from streamcut_engine.analysis.cache import StepStore, file_sig

    pid = make_ready_project(projects_dir, speechy(20))
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        svc = c.app.state.analysis
        p = svc.store.load(pid)
        cache = StepStore(Path(p.dir))
        legacy = svc._fingerprints(p, svc._cfg(), "small", cache, file_sig)
        for step, fp in legacy.items():  # as an old version wrote them (keep each file's mtime)
            path = cache.path(step)
            st = path.stat()
            data = json.loads(path.read_text(encoding="utf-8"))
            data["_meta"]["fingerprint"] = fp
            path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert svc._fingerprints(p, svc._cfg(), "small", cache, file_sig) == legacy  # same size and mtime
        steps = {s["name"]: s["done"] for s in c.get(f"/projects/{pid}/analysis").json()["steps"]}
        assert all(steps.values()), steps


def test_analysis_requires_ready_source(projects_dir, cfg_dir):
    store = ProjectStore(projects_dir)
    p = store.create("X", ProjectSource(kind=SourceKind.file), ProjectMetadata(title="X"))
    with client_for(projects_dir, Holder(FakeTranscriber())) as c:
        r = c.post(f"/projects/{p.id}/analysis", json={})
        assert r.status_code == 409
        assert r.json()["code"] == "source_not_ready"


def test_analysis_cut_off_by_closing_the_app_resumes_on_start(projects_dir, cfg_dir):
    """The app was closed mid-analysis: on the next start the analysis continues by itself."""
    pid = make_ready_project(projects_dir, speechy(5))
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    from streamcut_engine.schemas import AnalysisState, ProjectAnalysis

    p.analysis = ProjectAnalysis(status=AnalysisState.running, task_id="x")
    store.save(p)
    with client_for(projects_dir, Holder(FakeTranscriber())) as c:
        tasks = [t for t in c.get("/tasks").json() if t["kind"] == "analysis" and t["ref"] == pid]
        assert tasks, "analysis restarted automatically"
        deadline = time.time() + 30
        while time.time() < deadline and c.get(f"/projects/{pid}/analysis").json()["analysis"]["status"] != "done":
            time.sleep(0.1)
        assert c.get(f"/projects/{pid}/analysis").json()["analysis"]["status"] == "done"


def test_new_transcript_reruns_dependent_steps(projects_dir, cfg_dir):
    pid = make_ready_project(projects_dir, speechy(20))
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        (projects_dir / pid / "analysis" / "transcribe.json").unlink()
        steps = {s["name"]: s["done"] for s in c.get(f"/projects/{pid}/analysis").json()["steps"]}
        assert steps == {"transcribe": False, "audio": True, "text": False, "chat": True, "timeline": False, "classify": False, "scoring": False}
        calls = len(holder.tr.calls)
        updates = wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        # the same audio was transcribed before: the shared cache gives the identical transcript back,
        # the AI verdicts too; only the cheap steps after it run again
        assert len(holder.tr.calls) == calls
        stages = {u["stage"] for u in updates if u["stage"]}
        assert {"text", "timeline", "scoring"} <= stages <= {"transcribe", "text", "timeline", "scoring"}
        perf = c.get(f"/projects/{pid}/analysis").json()["analysis"]["perf"]
        assert perf["steps"]["transcribe"]["device"] == "cache" and perf["steps"]["classify"]["device"] == "cache"


def test_same_vod_in_another_project_reuses_the_costly_steps(projects_dir, cfg_dir):
    audio = np.concatenate([speechy(20), tone(2, amp=0.9), speechy(10)])
    first, second = make_ready_project(projects_dir, audio), make_ready_project(projects_dir, audio)
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        assert wait_task(ws, c.post(f"/projects/{first}/analysis", json={}).json()["id"])[-1]["status"] == "done"
        calls = len(holder.tr.calls)
        assert wait_task(ws, c.post(f"/projects/{second}/analysis", json={}).json()["id"])[-1]["status"] == "done"
        assert len(holder.tr.calls) == calls  # not transcribed again
        a, b = (json.loads((projects_dir / x / "analysis" / "transcribe.json").read_bytes()) for x in (first, second))
        assert a == b
        steps = c.get(f"/projects/{second}/analysis").json()["analysis"]["perf"]["steps"]
        assert steps["transcribe"]["device"] == steps["audio"]["device"] == "cache"
        assert [m["start"] for m in c.get(f"/projects/{first}/moments").json()["moments"]] ==             [m["start"] for m in c.get(f"/projects/{second}/moments").json()["moments"]]


def test_touching_the_audio_keeps_the_cache(projects_dir, cfg_dir):
    pid = make_ready_project(projects_dir, speechy(20))
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])
        wav_file = projects_dir / pid / "audio.wav"
        os.utime(wav_file, (time.time() + 100, time.time() + 100))  # same bytes, new mtime (copy, backup tool)
        steps = {s["name"]: s["done"] for s in c.get(f"/projects/{pid}/analysis").json()["steps"]}
        assert all(steps.values())


def test_auto_analyze_chains_import_into_the_analysis_queue(projects_dir, cfg_dir, sample_video):
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        body = c.post("/projects/from-file", json={"path": str(sample_video), "auto_analyze": True}).json()
        pid = body["project"]["id"]
        assert body["project"]["auto_analyze"] is True
        assert wait_task(ws, body["task"]["id"])[-1]["status"] == "done"
        while True:  # the analysis is queued by itself once the import is done
            msg = json.loads(ws.receive_text())
            if msg["type"] == "task" and msg["task"]["kind"] == "analysis" and msg["task"]["ref"] == pid:
                break
        updates = wait_task(ws, msg["task"]["id"])
        assert updates[-1]["status"] == "done", updates[-1]


def test_without_auto_analyze_nothing_is_chained(projects_dir, cfg_dir, sample_video):
    holder = Holder(FakeTranscriber())
    with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        body = c.post("/projects/from-file", json={"path": str(sample_video)}).json()
        wait_task(ws, body["task"]["id"])
        time.sleep(0.3)
        assert not [t for t in c.get("/tasks").json() if t["kind"] == "analysis"]
