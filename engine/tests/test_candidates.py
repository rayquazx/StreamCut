import numpy as np
import pytest

from streamcut_engine.analysis.config import load_emotes, load_yaml
from streamcut_engine.detect.candidates import Sentences, build_candidates, interest_curve, pick_peaks
from streamcut_engine.detect.scoring import Speech

from .test_scoring import FUNNY_T, N, RAGE_T, SAD_T, synthetic_timeline, synthetic_transcript


@pytest.fixture(scope="module")
def cfgs():
    return load_yaml("scoring.yaml"), load_yaml("candidates.yaml")


def test_peaks_merge_and_respect_the_hourly_budget():
    curve = np.zeros(3600, dtype=np.float32)
    for t, v in ((100, 0.9), (112, 0.8), (500, 0.7), (900, 0.6), (1300, 0.5)):
        curve[t] = v
    peaks = pick_peaks(curve, {"smooth_s": 1, "merge_s": 25, "per_hour": 3, "min_total": 1, "min_interest": 0.1})
    assert peaks == [100, 500, 900]  # 112 merged into 100; budget 3 per hour


def test_interest_ignores_chat_without_chat():
    cols = {k: np.zeros(100, dtype=np.float32) for k in ("chat_z", "loud_rel")}
    cols["chat_z"][50] = 9.0
    cfg = {"families": {"chat": {"weight": 0.5, "features": ["chat_z"]}, "audio": {"weight": 0.5, "features": ["loud_rel"]}}}
    assert interest_curve(cols, cfg, True)[50] > 0.4
    assert interest_curve(cols, cfg, False)[50] == 0


def test_sentence_snapping():
    tr = {"segments": [{"s": 0, "e": 9, "text": "", "words": [
        {"s": 0.0, "e": 0.5, "w": "Ну"}, {"s": 0.6, "e": 1.0, "w": "всё."}, {"s": 1.5, "e": 2.0, "w": "Он"},
        {"s": 2.1, "e": 3.0, "w": "умер!"}, {"s": 3.5, "e": 4.0, "w": "Как"}, {"s": 4.1, "e": 9.0, "w": "так"}]}]}
    s = Sentences(tr)
    assert s.spans == [(0.0, 1.0), (1.5, 3.0), (3.5, 9.0)]
    assert s.snap_start(2.5, 5) == 1.5  # back to the start of "Он умер!"
    assert s.snap_end(2.5, 5) == 3.0


def test_candidates_cover_the_events_with_clean_cuts(cfgs):
    scoring, cand = cfgs
    tr = synthetic_transcript()
    cands = build_candidates(synthetic_timeline(), tr, None, True, scoring, cand, load_emotes())
    speech = Speech(tr, 0.35)
    for t in (FUNNY_T, RAGE_T, SAD_T):
        assert any(abs(c.peak - t) <= 15 for c in cands), (t, [c.peak for c in cands])
    for c in cands:
        assert 15 <= c.end - c.start <= 90, (c.start, c.end)
        assert speech.word_at(c.start) is None and speech.word_at(c.end) is None
        assert c.ctx_start <= c.start <= c.peak <= c.end <= c.ctx_end <= N
        assert c.package["transcript"]


def test_package_carries_chat_and_audio_evidence(cfgs):
    from streamcut_engine.signals.chat_signals import analyze_chat

    scoring, cand = cfgs
    comments = [{"t": t * 2 + 0.5, "user": "u", "text": "hi", "emotes": []} for t in range(N // 2)]
    comments += [{"t": FUNNY_T + i * 0.1, "user": "u", "text": "KEKW KEKW", "emotes": ["KEKW"]} for i in range(60)]
    chat = {"comments": comments}
    tl = synthetic_timeline()
    tl["columns"].update(analyze_chat(chat, N, load_emotes(), {"window_s": 15, "baseline_window_s": 300}))
    c = min(build_candidates(tl, synthetic_transcript(), chat, True, scoring, cand, load_emotes()),
            key=lambda c: abs(c.peak - FUNNY_T))
    pkg = c.package
    assert pkg["chat"]["emote_categories"]["funny"] >= 60
    assert ["KEKW", 60] in pkg["chat"]["top_tokens"]
    assert any(e.startswith("laughter") for e in pkg["audio_events"])
    assert c.rule_scores["funny"] > c.rule_scores["sad"]
