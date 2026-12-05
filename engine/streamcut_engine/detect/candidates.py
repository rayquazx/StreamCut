"""Candidate moments for the context classifier (Phase 2).

1. interest curve: chat / audio / speech families of features, each a robust z-score against this VOD
2. peaks of the smoothed curve, merged when closer than `merge_s`, best `per_hour` kept
3. clip window around each peak (setup before, reaction after) snapped to sentence boundaries, then
   word pauses, never inside a word; 15..90 s
4. evidence package for the classifier: transcript lines, chat summary, audio events, rule scores

Times inside a package are seconds from the context start (small numbers read better for a model);
`Candidate.ctx_start` converts them back.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..signals.chat_signals import _categories, _compile, is_caps
from .scoring import Speech, _fit, _fit_length, _smooth, category_weights, compute_signals, score_window

Cols = dict[str, np.ndarray]

_SENTENCE_END = re.compile(r"[.!?…]+[\"»)]*$")
EVENT_NAMES = {
    "laugh": "laughter", "scream": "scream", "cry": "crying", "cheer": "cheering", "applause": "applause",
    "sigh": "sigh/gasp", "loud_peak": "loud spike", "silence_after": "silence after a spike",
}


@dataclass
class Candidate:
    id: str
    peak: float
    start: float
    end: float
    ctx_start: float
    ctx_end: float
    interest: float
    rule_scores: dict[str, int] = field(default_factory=dict)
    package: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


# --- interest curve --------------------------------------------------------------


def robust_unit(x: np.ndarray, z_cap: float) -> np.ndarray:
    """Robust z-score against the whole VOD, clipped to 0..z_cap and scaled to 0..1."""
    if len(x) == 0:
        return x
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med)))
    scale = 1.4826 * mad if mad > 1e-9 else max(float(np.std(x)), 1e-6)
    return np.clip((x - med) / scale, 0.0, z_cap) / z_cap


def rules_curve(signals: dict[str, np.ndarray], weights: dict[str, dict[str, float]], n: int) -> np.ndarray:
    """Strongest category of the rule-based scoring per second, 0..1 (quiet sad moments live here)."""
    curves = [sum((w * signals[s] for s, w in ws.items() if s in signals), np.zeros(n)) for ws in weights.values()]
    return np.clip(np.max(np.vstack(curves), axis=0) / 100.0, 0, 1).astype(np.float32) if curves else np.zeros(n)


def interest_curve(cols: Cols, cfg: dict[str, Any], has_chat: bool, rules: np.ndarray | None = None) -> np.ndarray:
    n = len(next(iter(cols.values()))) if cols else 0
    z_cap = float(cfg.get("z_cap", 6.0))
    total_w = 0.0
    curve = np.zeros(n, dtype=np.float32)
    for name, fam in (cfg.get("families") or {}).items():
        if name == "chat" and not has_chat:
            continue
        if name == "rules":
            if rules is not None:
                w = float(fam.get("weight", 1.0))
                curve += w * rules
                total_w += w
            continue
        feats = [robust_unit(cols[f].astype(np.float32), z_cap) for f in fam.get("features", []) if f in cols]
        if not feats:
            continue
        w = float(fam.get("weight", 1.0))
        curve += w * np.max(np.vstack(feats), axis=0)
        total_w += w
    return curve / total_w if total_w else curve


def pick_peaks(curve: np.ndarray, cfg: dict[str, Any]) -> list[int]:
    smooth = _smooth(curve, int(cfg.get("smooth_s", 5)))
    hours = len(curve) / 3600.0
    limit = int(min(max(round(float(cfg.get("per_hour", 10)) * hours), int(cfg.get("min_total", 6))),
                    int(cfg.get("max_total", 120))))
    merge = int(cfg.get("merge_s", 25))
    floor = float(cfg.get("min_interest", 0.12))
    taken: list[int] = []
    for t in np.argsort(-smooth, kind="stable"):
        if smooth[t] < floor or len(taken) >= limit:
            break
        if all(abs(int(t) - u) >= merge for u in taken):
            taken.append(int(t))
    return sorted(taken)


# --- sentence boundaries ---------------------------------------------------------


class Sentences:
    """Sentence spans from the word-timed transcript: a word ending in . ! ? … or a segment end closes one."""

    def __init__(self, transcript: dict[str, Any]) -> None:
        self.spans: list[tuple[float, float]] = []
        for seg in transcript.get("segments", []):
            words = seg.get("words") or []
            start: float | None = None
            for i, w in enumerate(words):
                s, e = float(w["s"]), max(float(w["e"]), float(w["s"]))
                start = s if start is None else start
                if _SENTENCE_END.search(str(w.get("w", ""))) or i == len(words) - 1:
                    self.spans.append((start, e))
                    start = None
        self.spans.sort()
        self.starts = [a for a, _ in self.spans]
        self.ends = sorted(b for _, b in self.spans)

    def snap_start(self, t: float, search: float) -> float | None:
        """Latest sentence start at or before t (start before the setup), else the nearest after."""
        before = [a for a in self.starts if t - search <= a <= t]
        if before:
            return max(before)
        after = [a for a in self.starts if t < a <= t + search]
        return min(after) if after else None

    def snap_end(self, t: float, search: float) -> float | None:
        """Earliest sentence end at or after t (keep the reaction), else the nearest before."""
        after = [b for b in self.ends if t <= b <= t + search]
        if after:
            return min(after)
        before = [b for b in self.ends if t - search <= b < t]
        return max(before) if before else None


def snap_clip(start: float, end: float, peak: float, sentences: Sentences, speech: Speech,
              bound: dict[str, Any], search: float, total: float) -> tuple[float, float]:
    """Sentence boundaries first, word pauses second, never inside a word; 15..90 s around the peak."""
    min_len, max_len = float(bound["min_len_s"]), float(bound["max_len_s"])
    pad, pause_search = float(bound["padding_s"]), float(bound["search_s"])
    s = sentences.snap_start(start, search)
    start = max(0.0, s - pad) if s is not None else speech.snap(start, pause_search, pad, is_start=True)
    e = sentences.snap_end(end, search)
    end = min(total, e + pad) if e is not None else speech.snap(end, pause_search, pad, is_start=False)
    if end - start < min_len:
        e = sentences.snap_end(min(total, start + min_len), search * 2)
        end = min(total, e + pad) if e is not None and e + pad - start >= min_len else min(total, start + min_len)
    if end - start > max_len:
        e = sentences.snap_end(start + max_len, search)
        end = e + pad if e is not None and e + pad - start <= max_len else start + max_len
    end = max(end, min(total, peak + 1))
    # final guard: never inside a word (only ever lengthens)
    w = speech.word_at(start)
    start = w.s if w else start
    w = speech.word_at(end)
    end = min(w.e, total) if w else end
    return round(start, 2), round(min(end, total), 2)


# --- evidence package ------------------------------------------------------------


def _clock(t: float) -> str:
    """Seconds from the context start: plain numbers are easier for a small model than mm:ss."""
    return f"{max(t, 0.0):.1f}s"


def transcript_lines(transcript: dict[str, Any], a: float, b: float, max_chars: int) -> list[str]:
    lines: list[str] = []
    used = 0
    for seg in transcript.get("segments", []):
        if seg["e"] <= a or seg["s"] >= b:
            continue
        text = " ".join(str(seg.get("text", "")).split())
        if not text:
            continue
        line = f"[{_clock(float(seg['s']) - a)}] {text}"
        if used + len(line) > max_chars:
            lines.append("[…]")
            break
        lines.append(line)
        used += len(line)
    return lines


def _meaningful(tok: str, known: set[str]) -> bool:
    """Emotes, emoji, ")))" and real words; not "в", "за", "is" (short lowercase words)."""
    return tok in known or not (tok.isalpha() and tok.islower() and len(tok) <= 2)


def chat_summary(chat: dict[str, Any] | None, a: float, b: float, emotes: dict[str, set[str]],
                 cols: Cols, cfg: dict[str, Any]) -> dict[str, Any] | None:
    comments = [c for c in (chat or {}).get("comments", []) if a <= float(c.get("t", 0)) < b]
    if not chat or not chat.get("comments"):
        return None
    compiled = _compile(emotes)
    known = set().union(*emotes.values()) if emotes else set()
    cats: Counter[str] = Counter()
    tokens: Counter[str] = Counter()
    caps = 0
    for c in comments:
        cats.update(_categories(c, compiled))
        caps += is_caps(c, known)
        tokens.update({tok for tok in str(c.get("text", "")).split() if _meaningful(tok, known)})
    ia, ib = int(a), max(int(b), int(a) + 1)
    ratio = float(np.max(cols["chat_ratio"][ia:ib])) if "chat_ratio" in cols and ib > ia else 0.0
    seen: set[str] = set()
    samples: list[str] = []
    for c in sorted(comments, key=lambda c: -len(str(c.get("text", "")))):
        text = " ".join(str(c.get("text", "")).split())[:80]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            samples.append(f"[{_clock(float(c['t']) - a)}] {text}")
        if len(samples) >= int(cfg.get("sample_messages", 8)):
            break
    return {
        "messages": len(comments),
        "peak_rate_vs_usual": round(ratio, 1),
        "emote_categories": dict(cats.most_common()),
        "top_tokens": [[tok, n] for tok, n in tokens.most_common(int(cfg.get("top_tokens", 10)))],
        "caps_messages": caps,
        "sample_messages": sorted(samples),
    }


def audio_events(signals: dict[str, np.ndarray], cols: Cols, a: float, b: float, threshold: float) -> list[str]:
    """Runs of an event signal above the threshold: "laughter 3s at 00:12.0 (strong)"."""
    out: list[tuple[float, str]] = []
    ia, ib = max(int(a), 0), int(np.ceil(b))
    for name, label in EVENT_NAMES.items():
        sig = signals.get(name)
        if sig is None:
            continue
        seg = sig[ia:ib] > threshold
        t = 0
        while t < len(seg):
            if not seg[t]:
                t += 1
                continue
            u = t
            while u < len(seg) and seg[u]:
                u += 1
            peak = float(np.max(sig[ia + t : ia + u]))
            extra = ""
            if name == "loud_peak" and "loud_rel" in cols:
                extra = f" +{float(np.max(cols['loud_rel'][ia + t : ia + u])):.0f} dB"
            strength = "strong" if peak > 0.85 else "moderate"
            out.append((ia + t - a, f"{label} {u - t}s at {_clock(ia + t - a)}{extra} ({strength})"))
            t = u
    return [s for _, s in sorted(out)]


# --- main --------------------------------------------------------------------------


def build_candidates(
    timeline: dict[str, Any],
    transcript: dict[str, Any],
    chat: dict[str, Any] | None,
    has_chat: bool,
    scoring_cfg: dict[str, Any],
    cfg: dict[str, Any],
    emotes: dict[str, set[str]],
) -> list[Candidate]:
    cols: Cols = {k: np.asarray(v, dtype=np.float32) for k, v in timeline["columns"].items()}
    n = int(timeline["seconds"])
    if n == 0:
        return []
    signals = {k: _fit(v, n) for k, v in compute_signals(cols, scoring_cfg).items()}
    weights = category_weights(scoring_cfg, has_chat)
    bound = scoring_cfg["boundaries"]
    speech = Speech(transcript, float(bound["pause_min_s"]))
    sentences = Sentences(transcript)
    curve = interest_curve(cols, cfg, has_chat, rules_curve(signals, weights, n))
    pkg_cfg = cfg.get("package", {})
    total = float(n)

    out: list[Candidate] = []
    for t in pick_peaks(curve, cfg):
        start, end = _fit_length(max(0.0, t - float(cfg.get("clip_before_s", 20))),
                                 min(total, t + 1 + float(cfg.get("clip_after_s", 12))), t,
                                 float(bound["min_len_s"]), float(bound["max_len_s"]), total)
        start, end = snap_clip(start, end, float(t), sentences, speech, bound,
                               float(cfg.get("sentence_search_s", 8)), total)
        ctx_a = max(0.0, min(start, t - float(cfg.get("context_before_s", 45))))
        ctx_b = min(total, max(end, t + float(cfg.get("context_after_s", 20))))
        totals, _ = score_window(int(start), max(int(np.ceil(end)), int(start) + 1), signals, weights,
                                 scoring_cfg.get("gates"))
        rule_scores = {c: int(round(min(100.0, v))) for c, v in totals.items()}
        package = {
            "context_seconds": round(ctx_b - ctx_a, 1),
            "peak_at": _clock(t - ctx_a),
            "suggested_clip": [_clock(start - ctx_a), _clock(end - ctx_a)],
            "transcript": transcript_lines(transcript, ctx_a, ctx_b, int(pkg_cfg.get("max_transcript_chars", 2500))),
            "chat": chat_summary(chat, ctx_a, ctx_b, emotes, cols, pkg_cfg) if has_chat else None,
            "audio_events": audio_events(signals, cols, ctx_a, ctx_b, float(pkg_cfg.get("event_threshold", 0.5))),
            "rule_scores": rule_scores,
        }
        out.append(Candidate(id=f"c{t}", peak=float(t), start=start, end=end, ctx_start=round(ctx_a, 2),
                             ctx_end=round(ctx_b, 2), interest=round(float(curve[t]), 3),
                             rule_scores=rule_scores, package=package))
    return out
