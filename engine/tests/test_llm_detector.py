"""Context classification: verdict checks, cache, failures, sanity layer, pipeline with a fake AI."""

import threading

import numpy as np
import pytest

from streamcut_engine.analysis.config import load_emotes, load_yaml
from streamcut_engine.detect import sanity
from streamcut_engine.detect.llm_detector import build_llm_moments, classify, normalize, run_classify
from streamcut_engine.errors import EngineError

from .test_scoring import FUNNY_T, N, SAD_T, synthetic_timeline, synthetic_transcript


class FakeAI:
    name, model = "ollama", "fake:1b"

    def __init__(self, answers=None, fail=0, error=None):
        self.calls = 0
        self.answers = answers or (lambda pkg: {"category": "funny"})
        self.fail, self.error = fail, error

    def complete_json(self, system, user, schema):
        self.calls += 1
        assert "Death, losing or failing" in system and schema["required"]
        if self.error:
            raise self.error
        if self.fail:
            self.fail -= 1
            return {"category": "lol"}  # not an allowed category -> retried
        return {"confidence": 0.9, "reasoning": "chat laughs", "start": 5, "end": 40,
                "hook_title": "Ну ты даёшь", "virality_score": 77, "category": "funny",
                **self.answers(user)}


@pytest.fixture(scope="module")
def cfgs():
    return load_yaml("scoring.yaml"), load_yaml("candidates.yaml")


def run(cfgs, ai, previous=None):
    scoring, cand = cfgs
    return run_classify(synthetic_timeline(), synthetic_transcript(), None, True, scoring, cand, load_emotes(),
                        ai, [], previous, threading.Event())


def test_normalize_fixes_percent_confidence_and_rejects_junk():
    v = normalize({"category": "Sad", "confidence": 85, "start": -3, "end": 500, "virality_score": 140}, 60)
    assert v["category"] == "sad" and v["confidence"] == 0.85
    assert (v["start"], v["end"], v["virality"]) == (0, 60, 100)
    with pytest.raises(ValueError):
        normalize({"category": "lol"}, 60)


def test_verdicts_are_cached_and_bad_answers_retried(cfgs):
    ai = FakeAI(fail=1)
    data = run(cfgs, ai)
    n = len(data["candidates"])
    assert n >= 3 and data["failures"] == 0
    assert ai.calls == n + 1  # one retry for the broken answer
    again = FakeAI()
    data2 = run(cfgs, again, previous=data)
    assert again.calls == 0 and data2["verdicts"] == data["verdicts"]


def test_dead_model_stops_early_and_rules_take_over(cfgs):
    ai = FakeAI(error=EngineError("network", "Cannot reach the AI", 502))
    data = run(cfgs, ai)
    assert ai.calls == 3  # three failures in a row, then no more calls
    assert data["failures"] == 3 and all(v is None for v in data["verdicts"].values())
    scoring, _ = cfgs
    moments = build_llm_moments(synthetic_timeline(), synthetic_transcript(), True, scoring, data)
    assert moments and all(m.source == "rules" for m in moments)


def test_ai_categories_none_dropped_and_titles_kept(cfgs):
    scoring, _ = cfgs
    ai = FakeAI()
    data = run(cfgs, ai)
    ids = list(data["verdicts"])
    data["verdicts"][ids[0]] = {**data["verdicts"][ids[0]], "category": "none"}
    moments = build_llm_moments(synthetic_timeline(), synthetic_transcript(), True, scoring, data)
    assert len(moments) <= len(ids) - 1
    m = moments[0]
    assert m.source == "llm" and m.title == "Ну ты даёшь" and m.virality == 77 and m.score == 77
    assert m.reasoning == "chat laughs"
    assert 15 <= m.end - m.start <= 90


def test_sanity_turns_funny_f_spam_into_sad():
    ev = {"sad_chat": 0.8, "funny_chat": 0.1, "chat_msgs": 40, "laughter": False}
    cat, conf, flags, review = sanity.check("funny", 0.9, ev)
    assert (cat, flags, review) == ("sad", ["sanity_downgrade"], True) and conf == pytest.approx(0.63)
    # with the streamer laughing the AI's "funny" stands
    assert sanity.check("funny", 0.9, {**ev, "laughter": True})[0] == "funny"
    # funny with no laughter anywhere: kept, but unsure
    cat, conf, flags, review = sanity.check("funny", 0.9, {"sad_chat": 0, "funny_chat": 0, "chat_msgs": 0,
                                                           "laughter": False})
    assert cat == "funny" and flags == ["no_laughter"] and review


def test_package_evidence_reads_chat_and_audio():
    ev = sanity.package_evidence({"chat": {"emote_categories": {"sad": 30, "funny": 10}},
                                  "audio_events": ["sigh/gasp 2s at 3.0s (strong)"]})
    assert ev == {"sad_chat": 0.75, "funny_chat": 0.25, "chat_msgs": 40, "laughter": False}


def test_rules_confidence():
    assert sanity.rules_confidence({"funny": 60, "sad": 0}) == 1.0
    assert sanity.rules_confidence({"funny": 30, "sad": 25}) < 0.4
    assert sanity.rules_confidence({"funny": 0}) == 0.0


def test_pipeline_with_a_fake_ai_makes_llm_moments(projects_dir, monkeypatch, tmp_path):
    """Whole analysis with a fake local model: classify step runs, moments carry the AI verdict, cache holds."""
    import json
    import shutil

    from fastapi.testclient import TestClient

    from streamcut_engine.analysis.config import config_dir
    from streamcut_engine.main import create_app

    from .analysis_fakes import FakeTranscriber, speechy, tone
    from .conftest import TOKEN
    from .test_analysis_pipeline import Holder, make_ready_project, wait_task

    dst = tmp_path / "config"
    shutil.copytree(config_dir(), dst)
    monkeypatch.setenv("STREAMCUT_CONFIG_DIR", str(dst))
    audio = np.concatenate([speechy(30), tone(2, amp=0.9), speechy(30)])
    chat = {"comments": [{"t": 31.0 + i * 0.1, "user": "u", "text": "F", "emotes": []} for i in range(30)]}
    pid = make_ready_project(projects_dir, audio, chat)
    ai = FakeAI(answers=lambda u: {"category": "sad", "reasoning": "чат пишет F"})
    holder = Holder(FakeTranscriber())
    app = create_app(token=TOKEN, projects_dir=projects_dir, analysis_engines=holder.factory)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        c.app.state.analysis.classifier = lambda: ai
        task = c.post(f"/projects/{pid}/analysis", json={}).json()
        updates = wait_task(ws, task["id"])
        assert updates[-1]["status"] == "done", updates[-1]
        assert "classify" in [u["stage"] for u in updates]
        assert ai.calls > 0
        moments = c.get(f"/projects/{pid}/moments").json()["moments"]
        listing = c.get(f"/projects/{pid}/moments").json()
        assert listing["classifier"] == "fake:1b"
        assert moments and moments[0]["source"] == "llm"
        assert moments[0]["category"] == "sad" and moments[0]["reasoning"] == "чат пишет F"
        assert moments[0]["confidence"] == 0.9 and moments[0]["needs_review"] is False
        data = json.loads((projects_dir / pid / "analysis" / "classify.json").read_text(encoding="utf-8"))
        assert data["model"] == "fake:1b" and data["failures"] == 0

        calls = ai.calls  # second run: everything cached, the model is not asked again
        task2 = c.post(f"/projects/{pid}/analysis", json={}).json()
        assert wait_task(ws, task2["id"])[-1]["status"] == "done"
        assert ai.calls == calls


def test_answer_language_is_named_and_foreign_script_dropped():
    from streamcut_engine.detect.prompt import user_message

    assert user_message({"a": 1}, None, "ru").endswith("Write reasoning and hook_title in Russian only.")
    assert "Write reasoning" not in user_message({"a": 1}, None, None)
    v = normalize({"category": "funny", "hook_title": "愤怒吐槽", "reasoning": "笑声"}, 60, "ru")
    assert v["hook_title"] == "" and v["reasoning"] == ""  # the title falls back to a transcript phrase
    assert normalize({"category": "funny", "hook_title": "Ну ты даёшь"}, 60, "ru")["hook_title"] == "Ну ты даёшь"


@pytest.mark.parametrize("raw, clean", [
    ("Лунась проебывается, чат спамит WW 😠#Лунась#rage#спам#критика", "Лунась проебывается, чат спамит WW 😠"),
    ("Слава плакал о своих проблемах 🥹😭 #SlavaSadness #TwitchChat", "Слава плакал о своих проблемах 🥹"),
    ("Дарина, проиграла 11.9, но в целом в норме 😔(#DorinaSad)", "Дарина, проиграла 11.9, но в целом в норме 😔"),
    ("Не расстроен, но проиграл 3-1 🤷\u200d♂️", "Не расстроен, но проиграл 3-1 🤷\u200d♂️"),
    ("Курьер и крики в чате 😂💥", "Курьер и крики в чате 😂"),
    ("#rage #стрим", ""),
    ("Чё, всё ржут! Телефон заблокировался :))))", "Чё, всё ржут! Телефон заблокировался :))))"),
])
def test_hook_title_drops_hashtags_and_extra_emoji(raw, clean):
    assert normalize({"category": "funny", "hook_title": raw}, 60, "ru")["hook_title"] == clean


def test_hook_title_is_cut_at_a_word_boundary():
    title = normalize({"category": "funny", "hook_title": "слово " * 20}, 60, "ru")["hook_title"]
    assert len(title) <= 60 and title.endswith("слово")
