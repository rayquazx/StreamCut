"""Twitch chat signals per second: message rate, bursts vs. the rolling average, emotes per category."""

from __future__ import annotations

from typing import Any

import numpy as np

from .audio import rolling_median
from .text import _window_mean


def message_categories(comment: dict[str, Any], emotes: dict[str, set[str]]) -> set[str]:
    """Categories whose emotes appear in a message (each counted once per message)."""
    text = str(comment.get("text") or "")
    tokens = text.split()
    names = set(comment.get("emotes") or []) | set(tokens)
    lowered = [t.lower() for t in tokens]
    found = set()
    for cat, dictionary in emotes.items():
        prefixes = tuple(e[:-1].lower() for e in dictionary if e.endswith("*") and len(e) > 1)
        emoji = [e for e in dictionary if not e.isascii() and not e.endswith("*") and not e.isalpha()]
        if (
            names & dictionary
            or any(e in text for e in emoji)
            or (prefixes and any(t.startswith(prefixes) for t in lowered))
        ):
            found.add(cat)
    return found


def analyze_chat(
    chat: dict[str, Any] | None,
    n_seconds: int,
    emotes: dict[str, set[str]],
    cfg: dict[str, Any],
) -> dict[str, list[float]]:
    n = max(1, n_seconds)
    msgs = np.zeros(n, dtype=np.float32)
    per_cat = {cat: np.zeros(n, dtype=np.float32) for cat in emotes}
    for c in (chat or {}).get("comments", []):
        t = int(float(c.get("t", 0)))
        if not 0 <= t < n:
            continue
        msgs[t] += 1
        for cat in message_categories(c, emotes):
            per_cat[cat][t] += 1

    window = int(cfg.get("window_s", 15))
    rate = _window_mean(msgs, window)
    baseline = np.maximum(
        rolling_median(rate, int(cfg.get("baseline_window_s", 300))),
        float(cfg.get("min_baseline_msgs_per_s", 0.2)),
    )
    has_chat = bool(chat and chat.get("comments"))
    return {
        "chat_msgs": msgs.tolist(),
        "chat_rate": rate.astype(np.float32).tolist(),
        "chat_ratio": (rate / baseline if has_chat else np.zeros(n)).astype(np.float32).tolist(),
        **{f"emote_{cat}": _window_mean(arr, window).astype(np.float32).tolist() for cat, arr in per_cat.items()},
    }
