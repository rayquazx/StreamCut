"""Rule-based checks after classification (AI or rules), and a confidence for the rules path.

Evidence is the same small dict for both paths:
  {"sad_chat": 0..1, "funny_chat": 0..1, "chat_msgs": int, "laughter": bool}
(shares of the categorised chat messages around the moment; laughter = streamer laughter in the audio).
"""

from __future__ import annotations

from typing import Any

import numpy as np

DEFAULTS = {
    "review_threshold": 0.6,     # below -> "needs review"
    "sad_chat_share": 0.5,       # F / RIP / Sadge share of the categorised chat that contradicts "funny"
    "min_chat_msgs": 5,          # fewer categorised messages say nothing
    "downgrade_factor": 0.7,     # confidence after switching funny -> sad
    "no_laughter_factor": 0.5,   # funny without any laughter anywhere
}


def package_evidence(package: dict[str, Any]) -> dict[str, Any]:
    chat = package.get("chat") or {}
    cats = chat.get("emote_categories") or {}
    total = sum(cats.values())
    return {
        "sad_chat": cats.get("sad", 0) / total if total else 0.0,
        "funny_chat": cats.get("funny", 0) / total if total else 0.0,
        "chat_msgs": int(total),
        "laughter": any(str(e).startswith("laughter") for e in package.get("audio_events") or []),
    }


def timeline_evidence(cols: dict[str, np.ndarray], signals: dict[str, np.ndarray], a: int, b: int) -> dict[str, Any]:
    def mean(name: str) -> float:
        x = cols.get(name)
        return float(np.mean(x[a:b])) if x is not None and b > a else 0.0

    emote = {c: mean(f"emote_{c}") for c in ("funny", "rage", "sad", "hype", "wholesome")}
    laugh = signals.get("laugh")
    return {
        "sad_chat": mean("chat_mix_sad"),
        "funny_chat": mean("chat_mix_funny"),
        "chat_msgs": int(round(sum(emote.values()) * max(b - a, 1))),
        "laughter": bool(laugh is not None and b > a and float(np.max(laugh[a:b])) > 0.5),
    }


def rules_confidence(scores: dict[str, int]) -> float:
    """Strong and clearly ahead of the runner-up -> confident; weak or a near tie -> unsure."""
    ranked = sorted(scores.values(), reverse=True) + [0, 0]
    top, second = ranked[0], ranked[1]
    if top <= 0:
        return 0.0
    return round(min(1.0, top / 60.0) * (0.5 + 0.5 * (top - second) / top), 2)


def check(category: str, confidence: float, evidence: dict[str, Any],
          cfg: dict[str, Any] | None = None) -> tuple[str, float, list[str], bool]:
    """-> (category, confidence, flags, needs_review)."""
    c = {**DEFAULTS, **(cfg or {})}
    flags: list[str] = []
    enough_chat = evidence.get("chat_msgs", 0) >= c["min_chat_msgs"]
    if category == "funny" and not evidence.get("laughter"):
        if enough_chat and evidence.get("sad_chat", 0) >= c["sad_chat_share"] \
                and evidence.get("sad_chat", 0) > evidence.get("funny_chat", 0):
            category = "sad"
            confidence *= c["downgrade_factor"]
            flags.append("sanity_downgrade")
        elif evidence.get("funny_chat", 0) <= 0.0:
            confidence *= c["no_laughter_factor"]
            flags.append("no_laughter")
    confidence = round(min(max(confidence, 0.0), 1.0), 2)
    needs_review = confidence < c["review_threshold"] or bool(flags)
    return category, confidence, flags, needs_review
