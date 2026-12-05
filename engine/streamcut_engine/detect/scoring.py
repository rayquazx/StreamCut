"""Moments from the per-second timeline (stage 3B).

1. features -> signals (0..1) per config/scoring.yaml
2. per category: points per second = sum(weight * signal), smoothed; peaks = candidates
3. window around a peak -> boundaries snapped to pauses between words (never mid-word),
   15..90 s, start moved to a strong hook if the first seconds are flat
4. score = sum over signals of weight * strongest value inside the clip (+ hook bonus),
   primary/secondary category, human-readable reasons
5. overlapping candidates collapse into the best one; top N; title = brightest phrase
"""

from __future__ import annotations

import bisect
import copy
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..analysis.config import CATEGORIES, tokenize

Cols = dict[str, np.ndarray]


@dataclass
class Word:
    s: float
    e: float


@dataclass
class Draft:
    category: str
    peak: float
    start: float
    end: float
    score: int = 0
    scores: dict[str, int] = field(default_factory=dict)
    secondary: str | None = None
    reasons: list[dict[str, Any]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    title: str = ""
    hook: bool = False
    # Phase 2: who decided and how sure (sanity.py); the AI path fills reasoning / virality
    confidence: float = 0.0
    reasoning: str | None = None
    virality: int | None = None
    needs_review: bool = False
    flags: list[str] = field(default_factory=list)
    source: str = "rules"


def merge_weights(cfg: dict[str, Any], overrides: dict[str, dict[str, float]] | None) -> dict[str, Any]:
    out = copy.deepcopy(cfg)
    for cat, weights in (overrides or {}).items():
        if cat in out.get("categories", {}):
            out["categories"][cat].update({k: float(v) for k, v in weights.items()})
    return out


# --- signals -------------------------------------------------------------------


def _rolling_max(x: np.ndarray, w: int) -> np.ndarray:
    if w <= 0 or len(x) == 0:
        return x
    padded = np.pad(x, (w, w), mode="edge")
    return np.max(np.lib.stride_tricks.sliding_window_view(padded, 2 * w + 1), axis=1)


def _smooth(x: np.ndarray, w: int) -> np.ndarray:
    if w <= 1 or len(x) == 0:
        return x
    return np.convolve(x, np.ones(w) / w, mode="same")


def _fit(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if len(x) >= n:
        return x[:n]
    return np.pad(x, (0, n - len(x)))


def silence_after(cols: Cols, spec: dict[str, Any]) -> np.ndarray:
    """1 over a loud spike (or scream) that is followed by `min_s` seconds of nobody talking.

    A cue for shock / sadness: the streamer goes quiet right after something happened.
    """
    n = len(next(iter(cols.values()))) if cols else 0
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    loud = cols.get("loud_rel", np.zeros(n))
    spike = (loud >= float(spec.get("spike_db", 10.0))) | (cols.get("scream", np.zeros(n)) >= 0.5)
    silent = (cols.get("speech", np.zeros(n)) < 0.2).astype(np.float32)
    k = max(1, int(spec.get("min_s", 4)))
    # share of silent seconds in [t+1, t+k]
    ahead = np.convolve(np.pad(silent, (0, k + 1)), np.ones(k), mode="valid")[1 : n + 1] / k
    hit = spike & (ahead >= float(spec.get("min_share", 0.85)))
    out = np.zeros(n, dtype=np.float32)
    for t in np.flatnonzero(hit):
        out[t : t + k + 1] = 1.0
    return out


DERIVED = {"silence_after": silence_after}


def compute_signals(cols: Cols, cfg: dict[str, Any]) -> dict[str, np.ndarray]:
    n = len(next(iter(cols.values()))) if cols else 0
    cols = dict(cols)
    for name, spec in (cfg.get("derived") or {}).items():
        if name in DERIVED and name not in cols:
            cols[name] = DERIVED[name](cols, spec or {})
    speech = _rolling_max(cols.get("speech", np.zeros(n)), 1)
    out: dict[str, np.ndarray] = {}
    talking = cols.get("speech", np.zeros(n)) > 0.3
    for name, spec in cfg.get("signals", {}).items():
        x = cols.get(spec["feature"], np.zeros(n)).astype(np.float32)
        lo, hi = float(spec["lo"]), float(spec["hi"])
        summed = spec.get("agg") == "sum"
        if summed:  # counts over the window; thresholds refer to the sum
            w = int(spec.get("window", 0))
            x = np.convolve(x, np.ones(2 * w + 1), mode="same").astype(np.float32)
        if spec.get("adaptive") and n:
            ref = x[talking] if spec.get("requires") == "speech" and talking.any() else x
            p_lo, p_hi = (float(np.percentile(ref, q)) for q in spec["adaptive"])
            if spec.get("kind") == "inverse":  # fire only on this stream's lowest values
                hi, lo = min(hi, p_lo), min(lo, p_hi)
                lo = min(lo, hi - 1e-3)
            else:  # fire only on this stream's highest values
                lo, hi = max(lo, p_lo), max(hi, p_hi)
                hi = max(hi, lo + 1e-3)
        if spec.get("kind") == "inverse":
            x = -_rolling_max(-x, int(spec.get("window", 0)))  # rolling min keeps "sustained" low values
            v = 1.0 - np.clip((x - lo) / (hi - lo), 0, 1)
        else:
            x = x if summed else _rolling_max(x, int(spec.get("window", 0)))
            v = np.clip((x - lo) / (hi - lo), 0, 1)
        if spec.get("requires") == "speech":
            v = v * (speech > 0.3)
        if "offspeech" in spec:  # game audio: events while the streamer is silent count less
            v = v * np.where(speech > 0.3, 1.0, float(spec["offspeech"]))
        if spec.get("scale_by"):  # e.g. a chat burst credited by the category's share of the emotes
            v = v * np.clip(cols.get(spec["scale_by"], np.zeros(n)), 0, 1)
        out[name] = v.astype(np.float32)
    return out


def category_weights(cfg: dict[str, Any], has_chat: bool) -> dict[str, dict[str, float]]:
    chat = set(cfg.get("chat_signals", []))
    result: dict[str, dict[str, float]] = {}
    for cat, weights in cfg.get("categories", {}).items():
        w = {k: float(v) for k, v in weights.items()}
        if not has_chat:
            total = sum(w.values())
            kept = {k: v for k, v in w.items() if k not in chat}
            scale = total / sum(kept.values()) if kept else 1.0
            w = {k: v * scale for k, v in kept.items()}
        result[cat] = w
    return result


# --- boundaries ----------------------------------------------------------------


class Speech:
    """Word timing index for snapping cuts to pauses."""

    def __init__(self, transcript: dict[str, Any], pause_min: float) -> None:
        self.words = [Word(float(w["s"]), max(float(w["e"]), float(w["s"])))
                      for seg in transcript.get("segments", []) for w in seg.get("words", [])]
        self.words.sort(key=lambda w: w.s)
        self.starts = [w.s for w in self.words]
        self.gaps: list[tuple[float, float]] = []
        prev = 0.0
        for w in self.words:
            if w.s - prev >= pause_min:
                self.gaps.append((prev, w.s))
            prev = max(prev, w.e)
        self.gaps.append((prev, float("inf")))
        self.gap_mid = [(a + min(b, a + 60)) / 2 for a, b in self.gaps]

    def word_at(self, t: float) -> Word | None:
        i = bisect.bisect_right(self.starts, t) - 1
        if i >= 0 and self.words[i].s < t < self.words[i].e:
            return self.words[i]
        return None

    def snap(self, t: float, search: float, padding: float, is_start: bool) -> float:
        """Nearest pause within +-search; otherwise at least move off a word."""
        best: float | None = None
        for a, b in self.gaps:
            if b < t - search or a > t + search:
                continue
            if a <= t <= b:  # already in a pause: keep, just respect padding
                cut = t
            else:
                cut = (max(a, b - padding) if b != float("inf") else a + padding) if is_start else min(b, a + padding)
            if best is None or abs(cut - t) < abs(best - t):
                best = cut
        if best is None:
            w = self.word_at(t)
            best = (w.s if is_start else w.e) if w else t
        return max(best, 0.0)


# --- scoring -------------------------------------------------------------------


def _bursts(x: np.ndarray, threshold: float = 0.5) -> int:
    above = x > threshold
    return int(np.sum(above[1:] & ~above[:-1]) + (1 if len(above) and above[0] else 0))


def _reason_label(template: str, name: str, cols: Cols, sig: np.ndarray, a: int, b: int) -> str:
    def raw(feature: str) -> np.ndarray:
        return cols.get(feature, np.zeros(1))[a:b] if b > a else np.zeros(1)

    values = {
        "ratio": f"{max(float(np.max(raw('chat_ratio'))), 1.0):.0f}",
        "db": f"{max(float(np.max(raw('loud_rel'))), 0.0):.0f}",
        "count": str(max(_bursts(sig[a:b]), 1)),
    }
    if name == "profanity":
        values["count"] = str(max(int(np.sum(raw("kw_profanity"))), 1))
    # "{count:всплеск|всплеска|всплесков}" -> Russian plural form for the count
    template = _PLURAL.sub(lambda m: ru_plural(int(values[m.group(1)]), m.group(2).split("|")), template)
    return template.format(**values)


_PLURAL = re.compile(r"\{(\w+):([^}]+)\}")


def ru_plural(n: int, forms: list[str]) -> str:
    """forms = [one, few, many]: 1 всплеск, 2 всплеска, 5 всплесков, 21 всплеск."""
    if len(forms) != 3:
        return forms[-1]
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def score_window(
    a: int, b: int, signals: dict[str, np.ndarray], weights: dict[str, dict[str, float]],
    gates: dict[str, Any] | None = None,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Category totals and per-signal points: weight * strongest value inside [a, b)."""
    peak = {name: float(np.max(sig[a:b])) if b > a else 0.0 for name, sig in signals.items()}
    totals: dict[str, float] = {}
    parts: dict[str, dict[str, float]] = {}
    for cat, w in weights.items():
        factor = 1.0
        if gates and cat in gates:
            if max((peak.get(sig, 0.0) for sig in gates[cat]), default=0.0) < float(gates.get("min", 0.3)):
                factor = float(gates.get("penalty", 0.4))
        parts[cat] = {name: weight * peak.get(name, 0.0) * factor for name, weight in w.items()}
        totals[cat] = sum(parts[cat].values())
    return totals, parts


def make_reasons(parts: dict[str, float], cols: Cols, signals: dict[str, np.ndarray], a: int, b: int,
                 cfg: dict[str, Any], hook_bonus: float = 0.0) -> list[dict[str, Any]]:
    """«Чат ×4 к среднему» +25, … for one category's per-signal points inside [a, b)."""
    reasons_cfg = cfg.get("reasons", {})
    out = [
        {"signal": name, "label": _reason_label(reasons_cfg.get(name, name), name, cols, signals[name], a, b),
         "points": int(round(pts))}
        for name, pts in sorted(parts.items(), key=lambda kv: kv[1], reverse=True) if pts >= 1.0 and name in signals
    ]
    if hook_bonus:
        out.append({"signal": "hook", "label": reasons_cfg.get("hook", "hook"), "points": int(hook_bonus)})
    return out


def _intensity(signals: dict[str, np.ndarray], weights: dict[str, float], a: int, b: int) -> float:
    return max((float(np.max(signals[n][a:b])) for n in weights if n in signals and b > a), default=0.0)


def build_moments(
    timeline: dict[str, Any],
    transcript: dict[str, Any],
    has_chat: bool,
    cfg: dict[str, Any],
) -> list[Draft]:
    cols: Cols = {k: np.asarray(v, dtype=np.float32) for k, v in timeline["columns"].items()}
    n = int(timeline["seconds"])
    if n == 0:
        return []
    # smoothing windows longer than a very short source return longer arrays: fit to the timeline
    signals = {k: _fit(v, n) for k, v in compute_signals(cols, cfg).items()}
    weights = category_weights(cfg, has_chat)
    cand_cfg, bound, hook_cfg = cfg["candidates"], cfg["boundaries"], cfg["hook"]
    speech = Speech(transcript, float(bound["pause_min_s"]))
    min_len, max_len = float(bound["min_len_s"]), float(bound["max_len_s"])
    total_len = float(n)

    # 1-2. candidate peaks per category
    peaks: list[tuple[float, int, str]] = []
    for cat, w in weights.items():
        curve = sum((weight * signals[name] for name, weight in w.items() if name in signals), np.zeros(n))
        curve = _smooth(np.asarray(curve, dtype=np.float32), int(cand_cfg["smooth_s"]))
        order = np.argsort(curve)[::-1]
        taken: list[int] = []
        for t in order:
            if curve[t] < float(cand_cfg["min_peak_score"]) or len(taken) >= int(cand_cfg["max_candidates"]) * 2:
                break
            if all(abs(int(t) - u) >= int(cand_cfg["min_peak_distance_s"]) for u in taken):
                taken.append(int(t))
                peaks.append((float(curve[t]), int(t), cat))

    drafts: list[Draft] = []
    for _, t, cat in sorted(peaks, reverse=True):
        start = max(0.0, t - float(cand_cfg["context_before_s"]))
        end = min(total_len, t + 1 + float(cand_cfg["context_after_s"]))
        start, end = _fit_length(start, end, t, min_len, max_len, total_len)

        # 3. hook: the first seconds should already carry the category
        hook_end = int(start + float(hook_cfg["window_s"]))
        has_hook = _intensity(signals, weights[cat], int(start), hook_end) >= float(hook_cfg["min_signal"])
        if not has_hook:
            limit = min(start + float(hook_cfg["max_shift_s"]), t)
            for s in range(int(start) + 1, int(limit) + 1):
                if _intensity(signals, weights[cat], s, s + 1) >= float(hook_cfg["min_signal"]):
                    start = max(0.0, s - 1.0)
                    has_hook = True
                    break
            start, end = _fit_length(start, end, t, min_len, max_len, total_len, keep_start=True)

        start = speech.snap(start, float(bound["search_s"]), float(bound["padding_s"]), is_start=True)
        end = speech.snap(end, float(bound["search_s"]), float(bound["padding_s"]), is_start=False)
        end = min(end, total_len)
        if end - start < min_len:  # snapping shrank it: extend the end to the next pause
            end = speech.snap(min(total_len, start + min_len), float(bound["search_s"]) * 2, float(bound["padding_s"]), False)
            end = max(end, min(total_len, start + min_len))
        if end - start > max_len:
            end = speech.snap(start + max_len, float(bound["search_s"]), float(bound["padding_s"]), False)
            if end - start > max_len:
                end = start + max_len
                w = speech.word_at(end)
                end = w.s if w else end

        # Final guard: never cut inside a word (only ever lengthens the clip).
        w = speech.word_at(start)
        start = w.s if w else start
        w = speech.word_at(end)
        end = min(w.e, total_len) if w else end

        # 4. score + reasons
        a, b = int(start), max(int(np.ceil(end)), int(start) + 1)
        totals, parts = score_window(a, b, signals, weights, cfg.get("gates"))
        bonus = float(hook_cfg["bonus"]) if has_hook else 0.0
        scores = {c: int(round(min(100.0, v + bonus))) for c, v in totals.items()}
        primary = max(scores, key=lambda c: scores[c])
        d = Draft(category=primary, peak=float(t), start=round(start, 2), end=round(end, 2),
                  score=scores[primary], scores=scores, hook=has_hook)
        sec = sorted((c for c in scores if c != primary), key=lambda c: scores[c], reverse=True)
        sc = cfg.get("secondary", {})
        if sec and scores[sec[0]] >= float(sc.get("min_score", 25)) and scores[sec[0]] >= float(sc.get("min_ratio", 0.6)) * d.score:
            d.secondary = sec[0]
        d.reasons = make_reasons(parts[primary], cols, signals, a, b, cfg, bonus if has_hook else 0.0)
        d.tags = [r["signal"] for r in d.reasons[:4]]
        drafts.append(d)

    # 5. dedupe: best first, drop overlapping
    drafts.sort(key=lambda d: (d.score, -d.start), reverse=True)
    kept: list[Draft] = []
    max_overlap = float(cfg["dedupe"]["max_overlap"])
    for d in drafts:
        if all(overlap(d.start, d.end, k.start, k.end) <= max_overlap for k in kept):
            kept.append(d)
        if len(kept) >= int(cand_cfg["max_candidates"]):
            break
    for d in kept:
        d.title = make_title(transcript, d.start, d.end, d.peak, int(cfg.get("title", {}).get("max_chars", 60)))
    return kept


def _fit_length(start: float, end: float, peak: int, min_len: float, max_len: float, total: float,
                keep_start: bool = False) -> tuple[float, float]:
    if end - start < min_len:
        missing = min_len - (end - start)
        if keep_start:
            end = min(total, end + missing)
        else:
            start, end = max(0.0, start - missing / 2), min(total, end + missing / 2)
        if end - start < min_len:  # hit a border
            start, end = (max(0.0, end - min_len), end) if end >= total else (start, min(total, start + min_len))
    if end - start > max_len:
        if keep_start:
            end = start + max_len
        else:
            start = max(start, peak - max_len / 2)
            end = start + max_len
    return start, end


def overlap(a1: float, b1: float, a2: float, b2: float) -> float:
    inter = max(0.0, min(b1, b2) - max(a1, a2))
    shorter = max(min(b1 - a1, b2 - a2), 1e-6)
    return inter / shorter


_JUNK = re.compile(r"\s+")


def make_title(transcript: dict[str, Any], start: float, end: float, peak: float, max_chars: int) -> str:
    """Brightest phrase in the window: exclamations, caps-ish words, closeness to the peak."""
    best: tuple[float, str] | None = None
    for seg in transcript.get("segments", []):
        if seg["e"] <= start or seg["s"] >= end:
            continue
        text = _JUNK.sub(" ", seg.get("text", "")).strip(" -—")
        if len(tokenize(text)) < 2:
            continue
        score = text.count("!") * 2 + text.count("?") * 0.5 + min(len(tokenize(text)), 8) * 0.2
        score -= abs((seg["s"] + seg["e"]) / 2 - peak) / 10.0
        if best is None or score > best[0]:
            best = (score, text)
    if best is None:
        m, s = divmod(int(peak), 60)
        h, m = divmod(m, 60)
        return f"Момент {h}:{m:02d}:{s:02d}" if h else f"Момент {m}:{s:02d}"
    text = best[1]
    if len(text) > max_chars:
        cut = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",.;:!?- ")
        text = cut + "…"
    return f"«{text}»"


__all__ = ["CATEGORIES", "Draft", "build_moments", "merge_weights", "overlap", "make_title"]
