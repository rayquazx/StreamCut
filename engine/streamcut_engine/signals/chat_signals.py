"""Chat signals per second: message rate and bursts, emotes per category and their mix, caps spam.

- chat_ratio: window rate / rolling median (kept for the «Чат ×N к среднему» reasons)
- chat_z: robust z-score of the window rate against the rolling median / MAD baseline
- emote_<cat>: messages with the category's emotes per second (window mean)
- chat_mix_<cat>: the category's share of all categorised messages in the window (0..1); a burst is
  credited to categories by this share, so "F F RIP Sadge" pushes toward sad, not funny
- caps_share: share of messages in the window written in CAPS (emotes ignored) -> rage
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .audio import rolling_median
from .text import _window_mean

_MIN_CAPS_LETTERS = 4


class _Dict:
    """One category's dictionary split into exact codes, case-insensitive prefixes and emoji."""

    def __init__(self, dictionary: set[str]) -> None:
        self.exact = dictionary
        self.prefixes = tuple(e[:-1].lower() for e in dictionary if e.endswith("*") and len(e) > 1)
        self.emoji = [e for e in dictionary if not e.isascii() and not e.endswith("*") and not e.isalpha()]

    def hits(self, text: str, names: set[str], lowered: list[str]) -> bool:
        return bool(
            names & self.exact
            or any(e in text for e in self.emoji)
            or (self.prefixes and any(t.startswith(self.prefixes) for t in lowered))
        )


def _compile(emotes: dict[str, set[str]]) -> dict[str, _Dict]:
    return {cat: _Dict(d) for cat, d in emotes.items()}


def _categories(comment: dict[str, Any], compiled: dict[str, _Dict]) -> set[str]:
    text = str(comment.get("text") or "")
    tokens = text.split()
    names = set(comment.get("emotes") or []) | set(tokens)
    lowered = [t.lower() for t in tokens]
    return {cat for cat, d in compiled.items() if d.hits(text, names, lowered)}


def message_categories(comment: dict[str, Any], emotes: dict[str, set[str]]) -> set[str]:
    """Categories whose emotes appear in a message (each counted once per message)."""
    return _categories(comment, _compile(emotes))


def is_caps(comment: dict[str, Any], known: set[str]) -> bool:
    """Shouting: >= 4 letters outside emote codes (`known`), all of them upper case."""
    skip = known | set(comment.get("emotes") or [])
    letters = [ch for tok in str(comment.get("text") or "").split() if tok not in skip for ch in tok if ch.isalpha()]
    return len(letters) >= _MIN_CAPS_LETTERS and all(ch.isupper() for ch in letters)


def _rolling_mad_z(rate: np.ndarray, window: int, floor: float) -> np.ndarray:
    med = rolling_median(rate, window)
    mad = rolling_median(np.abs(rate - med), window)
    scale = np.maximum(1.4826 * mad, floor)
    return (rate - med) / scale


def analyze_chat(
    chat: dict[str, Any] | None,
    n_seconds: int,
    emotes: dict[str, set[str]],
    cfg: dict[str, Any],
    contextual: dict[str, set[str]] | None = None,
) -> dict[str, list[float]]:
    n = max(1, n_seconds)
    msgs = np.zeros(n, dtype=np.float32)
    caps = np.zeros(n, dtype=np.float32)
    per_cat = {cat: np.zeros(n, dtype=np.float32) for cat in emotes}
    ctx_hits = {cat: np.zeros(n, dtype=np.float32) for cat in (contextual or {})}
    compiled, compiled_ctx = _compile(emotes), _compile(contextual or {})
    known = set().union(*emotes.values()) if emotes else set()
    for c in (chat or {}).get("comments", []):
        t = int(float(c.get("t", 0)))
        if not 0 <= t < n:
            continue
        msgs[t] += 1
        if is_caps(c, known):
            caps[t] += 1
        cats = _categories(c, compiled)
        for cat in cats:
            per_cat[cat][t] += 1
        for cat in _categories(c, compiled_ctx) - cats:
            ctx_hits[cat][t] += 1
    # A contextual emote (💀) counts only in seconds where its category already shows up.
    for cat, hits in ctx_hits.items():
        if cat in per_cat:
            near = _window_mean(per_cat[cat], 3) > 0
            per_cat[cat] += np.where(near, hits, 0.0).astype(np.float32)

    window = int(cfg.get("window_s", 15))
    rate = _window_mean(msgs, window)
    base_w = int(cfg.get("baseline_window_s", 300))
    min_base = float(cfg.get("min_baseline_msgs_per_s", 0.2))
    baseline = np.maximum(rolling_median(rate, base_w), min_base)
    has_chat = bool(chat and chat.get("comments"))
    z = _rolling_mad_z(rate, base_w, float(cfg.get("min_mad_msgs_per_s", 0.1))) if has_chat else np.zeros(n)

    windowed = {cat: _window_mean(arr, window) for cat, arr in per_cat.items()}
    total = np.sum(list(windowed.values()), axis=0) if windowed else np.zeros(n)
    mix = {cat: np.where(total > 1e-6, arr / np.maximum(total, 1e-6), 0.0) for cat, arr in windowed.items()}
    min_msgs = float(cfg.get("caps_min_msgs", 5)) / max(window, 1)
    caps_share = _window_mean(caps, window) / np.maximum(rate, min_msgs)
    return {
        "chat_msgs": msgs.tolist(),
        "chat_rate": rate.astype(np.float32).tolist(),
        "chat_ratio": (rate / baseline if has_chat else np.zeros(n)).astype(np.float32).tolist(),
        "chat_z": np.asarray(z, dtype=np.float32).tolist(),
        "caps_share": np.clip(caps_share, 0, 1).astype(np.float32).tolist(),
        **{f"emote_{cat}": arr.astype(np.float32).tolist() for cat, arr in windowed.items()},
        **{f"chat_mix_{cat}": arr.astype(np.float32).tolist() for cat, arr in mix.items()},
    }
