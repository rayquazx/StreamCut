"""Streamer profiles: id, corrections -> few-shot examples, custom emotes, baseline."""

import json
import shutil

import numpy as np
from fastapi.testclient import TestClient

from streamcut_engine.analysis.config import config_dir
from streamcut_engine.main import create_app
from streamcut_engine.profiles import ProfileStore, profile_id
from streamcut_engine.schemas import (Platform, Project, ProjectMetadata, ProjectSource, ProjectStatus, SourceKind,
                                      StreamerProfileUpdate)

from .analysis_fakes import FakeTranscriber, speechy, tone
from .conftest import TOKEN
from .test_analysis_pipeline import Holder, make_ready_project, wait_task
from .test_llm_detector import FakeAI


def project(pid="p1", channel=None, platform=None) -> Project:
    return Project(id=pid, name="Стрим", created_at=0, updated_at=0, dir=".", status=ProjectStatus.ready,
                   source=ProjectSource(kind=SourceKind.url if platform else SourceKind.file, platform=platform),
                   metadata=ProjectMetadata(title="Стрим", channel=channel))


def moment(mid="funny-100", category="funny"):
    return {"id": mid, "category": category, "title": "«ну всё»", "source": "llm", "reasoning": "chat laughs",
            "reasons": [{"signal": "burst_funny", "label": "Чат ×4 к среднему", "points": 25}]}


def test_profile_id_by_channel_or_project():
    assert profile_id(project(channel="Buster", platform=Platform.twitch)) == "twitch-buster"
    assert profile_id(project(channel="Buster")) == "project-p1"  # local file: no platform
    assert profile_id(project(channel="../../etc", platform=Platform.twitch)) == "twitch-etc"


def test_corrections_become_examples_latest_verdict_wins(tmp_path):
    store = ProfileStore(tmp_path)
    p = project(channel="buster", platform=Platform.twitch)
    store.record_feedback(p, moment("funny-100"), "confirm", None)
    store.record_feedback(p, moment("funny-200"), "reject", None)
    store.record_feedback(p, moment("funny-300"), "relabel", "sad")
    store.record_feedback(p, moment("funny-400"), "relabel", "rage")
    store.record_feedback(p, moment("funny-400"), "clear", None)  # undone
    other_vod = project(pid="p2", channel="Buster", platform=Platform.twitch)  # same streamer, another VOD
    ex = store.examples(other_vod)
    assert [e["editor_says"] for e in ex] == ["sad", "none", "funny"]  # relabel, reject, confirm
    assert ex[0]["evidence"] == ["Чат ×4 к среднему"] and ex[0]["detected"] == "funny"
    assert store.get(other_vod).feedback == 5
    assert store.examples(project(pid="x")) == []  # another streamer learns nothing


def test_custom_emotes_cleaned_and_baseline_counted_once(tmp_path):
    store = ProfileStore(tmp_path)
    p = project(channel="buster", platform=Platform.twitch)
    out = store.update(p, StreamerProfileUpdate(custom_emotes={"funny": [" busterLol ", "busterLol", ""], "nope": ["x"]}))
    assert out.custom_emotes == {"funny": ["busterLol"]} and store.custom_emotes(p) == {"funny": ["busterLol"]}
    cols = {"lufs": [-80, -20, -22, -24], "chat_rate": [1, 2, 3]}
    store.record_baseline(p, cols, "p1")
    store.record_baseline(p, cols, "p1")  # the same VOD again: not counted twice
    assert (store.get(p).vods, store.get(p).baseline_lufs, store.get(p).baseline_chat_rate) == (1, -22.0, 2.0)
    store.record_baseline(p, {"lufs": [-12.0], "chat_rate": [4]}, "p2")
    got = store.get(p)
    assert got.vods == 2 and got.baseline_lufs == -19.0 and got.baseline_chat_rate == 2.6


def test_correction_reaches_the_prompt_and_custom_emotes_reach_the_chat(projects_dir, monkeypatch, tmp_path):
    dst = tmp_path / "config"
    shutil.copytree(config_dir(), dst)
    monkeypatch.setenv("STREAMCUT_CONFIG_DIR", str(dst))
    audio = np.concatenate([speechy(30), tone(2, amp=0.9), speechy(30)])
    chat = {"comments": [{"t": 31.0 + i * 0.1, "user": "u", "text": "busterLol", "emotes": []} for i in range(30)]}
    pid = make_ready_project(projects_dir, audio, chat)
    prompts: list[str] = []

    def answer(user):
        prompts.append(user)
        return {}

    ai = FakeAI(answers=answer)
    holder = Holder(FakeTranscriber())
    app = create_app(token=TOKEN, projects_dir=projects_dir, analysis_engines=holder.factory)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        c.app.state.analysis.classifier = lambda: ai
        prof = c.put(f"/projects/{pid}/profile", json={"custom_emotes": {"funny": ["busterLol"]}}).json()
        assert prof["id"] == f"project-{pid}" and prof["custom_emotes"] == {"funny": ["busterLol"]}

        task = c.post(f"/projects/{pid}/analysis", json={}).json()
        assert wait_task(ws, task["id"])[-1]["status"] == "done"
        timeline = json.loads((projects_dir / pid / "analysis" / "timeline.json").read_text(encoding="utf-8"))
        assert max(timeline["columns"]["emote_funny"]) > 0  # the streamer's own emote counts as funny
        assert prompts and "Corrections" not in prompts[0]
        assert c.get(f"/projects/{pid}/profile").json()["vods"] == 1

        mid = c.get(f"/projects/{pid}/moments").json()["moments"][0]["id"]
        assert c.patch(f"/projects/{pid}/moments/{mid}", json={"category": "rage"}).status_code == 200
        assert c.get(f"/projects/{pid}/profile").json()["feedback"] == 1

        prompts.clear()
        task2 = c.post(f"/projects/{pid}/analysis", json={"reclassify": True}).json()
        assert wait_task(ws, task2["id"])[-1]["status"] == "done"
        assert prompts and all("Corrections this streamer's editor made" in u for u in prompts)
        assert '"editor_says": "rage"' in prompts[0]
        assert c.get(f"/projects/{pid}/profile").json()["vods"] == 1  # same VOD, counted once
