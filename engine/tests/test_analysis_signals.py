import threading

import numpy as np
import pytest

from streamcut_engine.analysis import wav
from streamcut_engine.signals.audio import analyze_audio, rolling_median
from streamcut_engine.signals.chat_signals import analyze_chat, is_caps, message_categories
from streamcut_engine.analysis.config import Lexicon, load_contextual_emotes, load_emotes, merged_lexicons, tokenize
from streamcut_engine.signals.text import analyze_text
from streamcut_engine.analysis.timeline import build_timeline
from streamcut_engine.transcribe import majority_language, run_transcription
from streamcut_engine.signals.yamnet import log_mel, mel_matrix

from .analysis_fakes import FakeEvents, FakeSentiment, FakeTranscriber, silence, speechy, tone, write_wav

AUDIO_CFG = {"block_s": 30, "baseline_window_s": 60, "events": {"laugh": ["Laughter", "Giggle"], "scream": ["Screaming"]}}


def test_wav_blocks_are_second_aligned(tmp_path):
    path = write_wav(tmp_path / "a.wav", speechy(65.5))
    blocks = list(wav.iter_blocks(path, 30))
    assert [b[0] for b in blocks] == [0, 30, 60]
    assert sum(len(b[1]) for b in blocks) == int(65.5 * 16000)
    assert wav.duration_s(path) == pytest.approx(65.5)


def test_silence_is_floor(tmp_path):
    path = write_wav(tmp_path / "s.wav", silence(10))
    out = analyze_audio(path, AUDIO_CFG, None, threading.Event())
    assert out["rms_db"] == [-70.0] * 10
    assert out["loud_rel"] == [0.0] * 10


def test_loud_peak_relative_to_rolling_median(tmp_path):
    audio = np.concatenate([speechy(40, 0.05), tone(2, amp=0.9), speechy(40, 0.05)])
    path = write_wav(tmp_path / "p.wav", audio)
    seen = []
    out = analyze_audio(path, AUDIO_CFG, FakeEvents(), threading.Event(), seen.append)
    rel = np.array(out["loud_rel"])
    assert int(np.argmax(rel)) in (40, 41)
    assert rel[40] > 15  # dB above the surrounding speech
    assert abs(rel[10]) < 3
    assert out["laugh"][40] > 0.9 and out["laugh"][10] < 0.01
    assert seen[-1] == 1.0


def test_lufs_of_full_scale_997hz_sine(tmp_path):
    # BS.1770 calibration: a 0 dBFS 997 Hz sine (mono) reads about -3 LUFS.
    path = write_wav(tmp_path / "t.wav", tone(5, freq=997, amp=1.0))
    out = analyze_audio(path, AUDIO_CFG, None, threading.Event())
    assert out["lufs"][2] == pytest.approx(-3.0, abs=0.5)


def test_rolling_median():
    x = np.array([0, 0, 0, 10, 0, 0, 0], dtype=np.float32)
    assert rolling_median(x, 3).tolist() == [0, 0, 0, 0, 0, 0, 0]


def test_lexicon_prefix_exact_phrase():
    lex = Lexicon.parse("# comment\nбля*\nсука\nкакого черта\n")
    tokens = tokenize("Блять, сука! Какого чёрта")
    assert lex.match_positions(tokens) == [0, 1, 2]
    assert not lex.matches("суками")  # exact term, not a prefix


def test_text_signals():
    transcript = {"segments": [
        {"s": 1.0, "e": 3.0, "text": "блять это пиздец!", "words": [
            {"s": 1.0, "e": 1.4, "w": "блять"}, {"s": 1.5, "e": 1.8, "w": "это"}, {"s": 2.0, "e": 3.0, "w": "пиздец!"}]},
        {"s": 6.0, "e": 7.0, "text": "грустно", "words": [{"s": 6.0, "e": 7.0, "w": "грустно"}]},
    ]}
    out = analyze_text(transcript, 10, merged_lexicons(), {"pause_min_s": 0.4}, FakeSentiment(), threading.Event())
    assert out["kw_profanity"][1] == 1 and out["kw_profanity"][2] == 1
    assert out["kw_sad"][6] == 1
    assert out["pause"][3] == pytest.approx(3.0)  # 3.0 -> 6.0 gap
    assert out["words"][1] == 2
    assert out["exclaim"][1] == 1
    assert out["sent_pos"][1] == pytest.approx(0.7)
    assert out["speech"][1] == pytest.approx(0.7)


@pytest.mark.parametrize("phrase", ["I'm dead", "I'm dying here", "он сдох", "меня убили", "got killed again"])
def test_death_words_never_count_as_funny(phrase):
    assert not merged_lexicons()["funny"].match_positions(tokenize(phrase))


@pytest.mark.parametrize("phrase", ["он сдох", "меня убили", "got killed again", "why did i die"])
def test_in_game_deaths_lean_rage_or_sad(phrase):
    lex, tokens = merged_lexicons(), tokenize(phrase)
    assert lex["rage"].match_positions(tokens) or lex["sad"].match_positions(tokens)


def test_ambiguous_emotes_are_not_category_cues():
    emotes = load_emotes()
    for text in ("Kappa", "ResidentSleeper", "💀"):
        assert message_categories({"text": text, "emotes": []}, emotes) == set(), text


def test_chat_burst_and_emotes():
    comments = [{"t": t + 0.5, "user": "u", "text": "hi", "emotes": []} for t in range(0, 300, 2)]  # 0.5 msg/s
    comments += [{"t": 150 + i * 0.1, "user": "u", "text": "KEKW KEKW", "emotes": ["KEKW"]} for i in range(60)]
    comments += [{"t": 200.2, "user": "u", "text": "F", "emotes": []}, {"t": 201.0, "user": "u", "text": "😡", "emotes": []}]
    out = analyze_chat({"comments": comments}, 300, load_emotes(), {"window_s": 15, "baseline_window_s": 300})
    ratio = np.array(out["chat_ratio"])
    assert ratio[152] > 3  # burst x>3 vs average
    assert 0.5 < ratio[50] < 1.5
    assert out["emote_funny"][152] > 0 and out["emote_funny"][50] == 0
    assert out["emote_sad"][200] > 0 and out["emote_rage"][201] > 0


def test_message_categories():
    emotes = load_emotes()
    assert message_categories({"text": "LUL lol", "emotes": []}, emotes) == {"funny"}
    assert message_categories({"text": "Madge 😭", "emotes": []}, emotes) == {"rage", "sad"}
    assert message_categories({"text": "hello", "emotes": []}, emotes) == set()


def test_no_chat_gives_zero_columns():
    out = analyze_chat(None, 5, load_emotes(), {})
    assert out["chat_ratio"] == [0.0] * 5


def test_timeline_merges_and_pads():
    t = build_timeline(4, {"a": [1, 2]}, {"b": [1, 2, 3, 4, 5]})
    assert t["seconds"] == 4
    assert t["columns"] == {"a": [1, 2, 0, 0], "b": [1, 2, 3, 4]}


def test_yamnet_frontend_shapes():
    m = mel_matrix()
    assert m.shape == (257, 64) and m[0].sum() == 0
    mel = log_mel(tone(1.0))
    assert mel.shape == (98, 64)
    assert np.isfinite(mel).all()


class _LangByChunk(FakeTranscriber):
    """Chunk 1 is Russian, then English; the third detection is unsure (music); English after that."""

    def __init__(self) -> None:
        super().__init__()
        self.detections = iter([("ru", 0.95), ("en", 0.9), ("ru", 0.3)])

    def detect_language(self, audio, languages):
        return next(self.detections, ("en", 0.9))


def test_language_is_detected_per_chunk(tmp_path):
    path = write_wav(tmp_path / "a.wav", speechy(80))
    tr = _LangByChunk()
    cfg = {"chunk_s": 20, "chunk_search_s": 4, "languages": ["ru", "en"]}
    out = run_transcription(path, tmp_path / "analysis", tr, cfg, "fp", threading.Event(), lambda *_: None)
    langs = [sp["language"] for sp in out["languages"]]
    assert langs[0] == "ru" and langs[1] == "en"
    assert langs[2] == "en"  # unsure guess keeps the previous chunk's language
    assert [lang for _, lang in tr.calls] == langs  # each chunk was transcribed in its own language
    assert out["language"] == "en"  # majority by time


def test_forced_language_skips_detection(tmp_path):
    path = write_wav(tmp_path / "a.wav", speechy(50))
    tr = _LangByChunk()
    out = run_transcription(path, tmp_path / "analysis", tr, {"chunk_s": 20, "chunk_search_s": 4, "languages": ["ru"]},
                            "fp", threading.Event(), lambda *_: None)
    assert {sp["language"] for sp in out["languages"]} == {"ru"}
    assert majority_language([], "en") == "en"


def _chatter(n: int = 600, every: float = 2.0) -> list[dict]:
    return [{"t": t * every + 0.5, "user": "u", "text": "hi chat", "emotes": []} for t in range(int(n / every))]


def _burst(t0: float, texts: list[str], count: int = 80) -> list[dict]:
    return [{"t": t0 + i * 0.1, "user": f"u{i}", "text": texts[i % len(texts)], "emotes": []} for i in range(count)]


def test_f_spam_burst_is_sad_not_funny():
    comments = _chatter() + _burst(300, ["F", "F", "RIP", "Sadge", "F в чат"])
    out = analyze_chat({"comments": comments}, 600, load_emotes(), {"window_s": 15, "baseline_window_s": 300})
    assert max(out["chat_z"][300:310]) > 5  # a real burst...
    assert out["chat_mix_sad"][305] > 0.9 and out["chat_mix_funny"][305] == 0  # ...credited to sad only


def test_skull_counts_as_laughter_only_next_to_laughter():
    emotes, ctx = load_emotes(), load_contextual_emotes()
    alone = analyze_chat({"comments": _chatter() + _burst(300, ["💀"])}, 600, emotes, {}, ctx)
    assert max(alone["emote_funny"]) == 0
    mixed = analyze_chat({"comments": _chatter() + _burst(300, ["KEKW", "💀", "💀"])}, 600, emotes, {}, ctx)
    plain = analyze_chat({"comments": _chatter() + _burst(300, ["KEKW", "hi", "hi"])}, 600, emotes, {}, ctx)
    assert mixed["emote_funny"][305] > plain["emote_funny"][305] * 2


def test_caps_spam_ignores_emote_codes():
    emotes = load_emotes()
    assert is_caps({"text": "WHAT ARE YOU DOING"}, set().union(*emotes.values()))
    assert not is_caps({"text": "KEKW KEKW OMEGALUL"}, set().union(*emotes.values()))
    assert not is_caps({"text": "ok"}, set())
    out = analyze_chat({"comments": _chatter() + _burst(300, ["КАК ТАК ВООБЩЕ", "NOOOO WAY"])}, 600, emotes, {})
    assert out["caps_share"][305] > 0.5 and out["caps_share"][100] == 0


def test_hype_and_wholesome_emotes():
    emotes = load_emotes()
    assert message_categories({"text": "POGGERS CLUTCH 🔥", "emotes": []}, emotes) == {"hype"}
    assert message_categories({"text": "спасибо <3", "emotes": []}, emotes) == {"wholesome"}
    assert message_categories({"text": "WTF bruh", "emotes": []}, emotes) == {"rage"}
