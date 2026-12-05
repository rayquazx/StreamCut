import json
from pathlib import Path

import numpy as np
import pytest

from streamcut_engine.analysis.config import load_yaml
from streamcut_engine.detect.scoring import Speech, build_moments, make_title, merge_weights, overlap
from streamcut_engine.detect.moments import migrate_edits
from streamcut_engine.schemas import MomentEdit

N = 600
FUNNY_T, RAGE_T, SAD_T = 100, 300, 500


def synthetic_transcript(n: int = N) -> dict:
    """Words every 0.5 s, a 0.6 s pause every ~7 s; one exclamation near each event."""
    segments = []
    t = 0.0
    k = 0
    while t < n - 8:
        words = []
        for i in range(12):
            s = t + i * 0.5
            words.append({"s": round(s, 2), "e": round(s + 0.4, 2), "w": f"w{k}_{i}"})
        text = " ".join(w["w"] for w in words)
        if abs(t - FUNNY_T) < 4:
            text = "ахаха да ты что ну это вообще!"
        segments.append({"s": words[0]["s"], "e": words[-1]["e"], "text": text, "words": words})
        t += 6.6  # 12 words (6 s) + 0.6 s pause
        k += 1
    return {"segments": segments, "language": "ru"}


def synthetic_timeline(with_chat: bool = True) -> dict:
    z = lambda: np.zeros(N)  # noqa: E731
    cols = {name: z() for name in [
        "chat_ratio", "chat_z", "caps_share", "emote_funny", "emote_rage", "emote_sad", "emote_hype", "emote_wholesome",
        "chat_mix_funny", "chat_mix_rage", "chat_mix_sad", "chat_mix_hype", "chat_mix_wholesome", "laugh", "scream", "applause", "cry",
        "loud_rel", "kw_profanity", "kw_funny", "kw_rage", "kw_sad", "exclaim", "sent_neg", "sent_pos",
    ]}
    cols["speech"] = np.ones(N)
    cols["speech_rate"] = np.full(N, 2.2)
    cols["chat_ratio"][:] = 1.0 if with_chat else 0.0
    # funny: chat x5 + KEKW + laughter
    if with_chat:
        cols["chat_ratio"][FUNNY_T - 3 : FUNNY_T + 10] = 5.0
        cols["chat_z"][FUNNY_T - 3 : FUNNY_T + 10] = 8.0
        cols["emote_funny"][FUNNY_T - 2 : FUNNY_T + 10] = 1.0
        cols["chat_mix_funny"][FUNNY_T - 3 : FUNNY_T + 10] = 1.0
    cols["laugh"][FUNNY_T : FUNNY_T + 3] = 0.9
    cols["laugh"][FUNNY_T + 6 : FUNNY_T + 8] = 0.9
    cols["exclaim"][FUNNY_T] = 1
    cols["sent_pos"][FUNNY_T - 2 : FUNNY_T + 3] = 0.9
    # rage: scream + profanity + loud
    cols["scream"][RAGE_T : RAGE_T + 3] = 0.9
    cols["kw_profanity"][RAGE_T - 1 : RAGE_T + 2] = 2
    cols["loud_rel"][RAGE_T : RAGE_T + 3] = 16
    cols["sent_neg"][RAGE_T - 2 : RAGE_T + 4] = 0.9
    # sad: slow quiet speech + Sadge + sad words
    cols["speech_rate"][SAD_T - 5 : SAD_T + 10] = 0.8  # rare for the stream (2.5 %)
    cols["loud_rel"][SAD_T - 5 : SAD_T + 10] = -9
    if with_chat:
        cols["emote_sad"][SAD_T - 2 : SAD_T + 10] = 0.7
    cols["kw_sad"][SAD_T : SAD_T + 2] = 1
    cols["sent_neg"][SAD_T - 5 : SAD_T + 10] = 0.85
    return {"seconds": N, "columns": {k: v.tolist() for k, v in cols.items()}}


@pytest.fixture(scope="module")
def cfg():
    return load_yaml("scoring.yaml")


def _near(moments, t, cat):
    return next((m for m in moments if m.category == cat and m.start <= t <= m.end), None)


def test_categories_and_scores(cfg):
    moments = build_moments(synthetic_timeline(), synthetic_transcript(), True, cfg)
    funny, rage, sad = _near(moments, FUNNY_T, "funny"), _near(moments, RAGE_T, "rage"), _near(moments, SAD_T, "sad")
    assert funny and rage and sad, [(m.category, m.start, m.end, m.score) for m in moments]
    assert funny.score >= 60
    assert rage.score >= 50
    assert sad.score >= 45
    labels = [r["label"] for r in funny.reasons]
    assert "Чат ×5 к среднему, смеются" in labels
    assert "Смех — 2 всплеска" in labels  # two separate laughter bursts, plural form
    assert sum(r["points"] for r in funny.reasons) == pytest.approx(funny.score, abs=2)
    assert {r["signal"] for r in rage.reasons} >= {"scream", "profanity"}
    assert any(r["label"] == "Мат — 6 раз" for r in rage.reasons)
    assert {r["signal"] for r in sad.reasons} >= {"emote_sad", "slow_speech", "quiet"}
    assert funny.scores["funny"] > funny.scores["sad"]


def test_without_chat_still_detects_and_reweights(cfg):
    moments = build_moments(synthetic_timeline(with_chat=False), synthetic_transcript(), False, cfg)
    funny = _near(moments, FUNNY_T, "funny")
    assert funny is not None and funny.score >= 35
    assert not any(r["signal"].startswith(("chat", "emote")) for m in moments for r in m.reasons)


def test_boundaries_on_pauses_and_lengths(cfg):
    transcript = synthetic_transcript()
    speech = Speech(transcript, 0.35)
    moments = build_moments(synthetic_timeline(), transcript, True, cfg)
    assert moments
    for m in moments:
        assert 15 <= m.end - m.start <= 90, (m.start, m.end)
        assert speech.word_at(m.start) is None, f"start {m.start} cuts a word"
        assert speech.word_at(m.end) is None, f"end {m.end} cuts a word"
        assert m.start <= m.peak <= m.end


def test_no_overlapping_duplicates(cfg):
    moments = build_moments(synthetic_timeline(), synthetic_transcript(), True, cfg)
    for i, a in enumerate(moments):
        for b in moments[i + 1 :]:
            assert overlap(a.start, a.end, b.start, b.end) <= cfg["dedupe"]["max_overlap"]
    # the funny event triggers funny/rage/sad curves; only one moment remains there
    assert sum(1 for m in moments if m.start <= FUNNY_T <= m.end) == 1


def test_hook_moves_start_to_reaction(cfg):
    moments = build_moments(synthetic_timeline(), synthetic_transcript(), True, cfg)
    rage = _near(moments, RAGE_T, "rage")
    assert rage.hook
    assert RAGE_T - rage.start <= cfg["hook"]["window_s"] + 1.5  # reaction within the first seconds


def test_quiet_timeline_yields_nothing(cfg):
    tl = synthetic_timeline()
    cols = {k: [0.0] * N for k in tl["columns"]}
    cols["speech"] = [1.0] * N
    cols["speech_rate"] = [2.2] * N
    assert build_moments({"seconds": N, "columns": cols}, synthetic_transcript(), True, cfg) == []


def test_weight_override_changes_score(cfg):
    base = _near(build_moments(synthetic_timeline(), synthetic_transcript(), True, cfg), FUNNY_T, "funny")
    boosted_cfg = merge_weights(cfg, {"funny": {"laugh": 60}})
    boosted = _near(build_moments(synthetic_timeline(), synthetic_transcript(), True, boosted_cfg), FUNNY_T, "funny")
    assert boosted.score > base.score
    assert cfg["categories"]["funny"]["laugh"] != 60  # original config untouched


def test_title_is_brightest_phrase():
    tr = synthetic_transcript()
    assert make_title(tr, FUNNY_T - 10, FUNNY_T + 10, FUNNY_T, 60) == "«ахаха да ты что ну это вообще!»"
    long = {"segments": [{"s": 0, "e": 5, "text": "очень " * 30 + "!", "words": []}]}
    title = make_title(long, 0, 5, 2, 30)
    assert title.startswith("«") and title.endswith("…»") and len(title) <= 32
    assert make_title({"segments": []}, 0, 20, 75, 60) == "Момент 1:15"


def test_migrate_edits_follow_overlap():
    old = [{"id": "funny-100", "start": 90, "end": 120}, {"id": "rage-300", "start": 290, "end": 320}]
    new = [{"id": "funny-101", "start": 92, "end": 121}, {"id": "sad-500", "start": 490, "end": 520}]
    edits = {"funny-100": MomentEdit(selected=True, vote=1), "rage-300": MomentEdit(selected=True)}
    out = migrate_edits(old, new, edits)
    assert set(out) == {"funny-101"} and out["funny-101"].vote == 1


def test_ru_plural():
    from streamcut_engine.detect.scoring import ru_plural

    forms = ["всплеск", "всплеска", "всплесков"]
    assert [ru_plural(n, forms) for n in (1, 2, 5, 11, 21, 22, 112)] == [
        "всплеск", "всплеска", "всплесков", "всплесков", "всплеск", "всплеска", "всплесков",
    ]


def test_detector_registry():
    from streamcut_engine.detect.base import HeuristicDetector, get_detector
    from streamcut_engine.errors import EngineError

    assert isinstance(get_detector("heuristic"), HeuristicDetector)
    assert isinstance(get_detector(None), HeuristicDetector)  # older scoring.yaml without the key
    with pytest.raises(EngineError) as exc:
        get_detector("magic")
    assert exc.value.code == "invalid_config"


def test_death_with_f_spam_is_not_funny(cfg):
    """The Phase 0 bug end to end: a death with chat spamming F/RIP at 10x the usual rate."""
    from streamcut_engine.analysis.config import load_contextual_emotes, load_emotes
    from streamcut_engine.signals.chat_signals import analyze_chat

    death = 300
    comments = [{"t": t * 2 + 0.5, "user": "u", "text": "hi", "emotes": []} for t in range(N // 2)]
    comments += [{"t": death + i * 0.1, "user": "u", "text": ["F", "RIP", "F", "Sadge"][i % 4], "emotes": []}
                 for i in range(100)]
    chat = analyze_chat({"comments": comments}, N, load_emotes(), {"window_s": 15, "baseline_window_s": 300},
                        load_contextual_emotes())
    tl = synthetic_timeline(with_chat=False)
    tl["columns"].update(chat)
    tl["columns"]["scream"] = [0.9 if death <= t < death + 2 else 0.0 for t in range(N)]  # "NOOO" on death
    tl["columns"]["loud_rel"] = [16.0 if death <= t < death + 2 else 0.0 for t in range(N)]
    m = next(m for m in build_moments(tl, synthetic_transcript(), True, cfg) if m.start <= death <= m.end)
    assert m.category in ("sad", "rage"), (m.category, m.scores)
    assert m.scores["sad"] > m.scores["funny"]
    assert any(r["signal"] == "burst_sad" for r in m.reasons)


def test_silence_after_a_spike():
    from streamcut_engine.detect.scoring import silence_after

    n = 60
    cols = {"loud_rel": np.zeros(n), "speech": np.ones(n), "scream": np.zeros(n)}
    cols["loud_rel"][20] = 15
    cols["speech"][21:28] = 0  # nobody talks for 7 s after the spike
    cols["loud_rel"][40] = 15  # a second spike, but the streamer keeps talking
    out = silence_after(cols, {"spike_db": 10, "min_s": 4})
    assert out[20] == 1 and out[24] == 1
    assert out[40] == 0 and out[10] == 0


def test_game_laughter_without_speech_counts_less(cfg):
    from streamcut_engine.detect.scoring import compute_signals

    n = 200
    cols = {k: np.zeros(n, dtype=np.float32) for k in ("laugh", "speech")}
    cols["laugh"][50] = cols["laugh"][150] = 0.9
    cols["speech"][145:156] = 1.0  # only the second laugh happens while the streamer talks
    sig = compute_signals(cols, cfg)["laugh"]
    assert sig[150] == pytest.approx(1.0) and sig[50] == pytest.approx(0.5)
