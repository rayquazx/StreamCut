"""«Trim to the limit»: a new clip end within a platform's length limit, placed in a pause between words."""

from __future__ import annotations

from typing import Any

SEARCH_BACK_S = 10.0  # look for a pause this far before the limit
PAD_S = 0.25  # keep a little air after the last word


def words_between(segments: list[dict[str, Any]] | None, a: float, b: float) -> list[tuple[float, float]]:
    """(start, end) of every transcript word that starts before b and ends after a, in time order."""
    out: list[tuple[float, float]] = []
    for seg in segments or []:
        for w in seg.get("words") or []:  # transcribe.json words are compact: {"s", "e", "w", "p"}
            ws, we = float(w.get("s", 0.0)), float(w.get("e", 0.0))
            if we > a and ws < b:
                out.append((ws, we))
    out.sort()
    return out


def fit_end(words: list[tuple[float, float]], start: float, limit: float) -> float:
    """The latest good end ≤ limit (source seconds): after the word followed by the longest pause
    in the last SEARCH_BACK_S seconds; never inside a word; the limit itself when nobody speaks there."""
    best: tuple[float, float] | None = None  # (gap, end)
    for i, (ws, we) in enumerate(words):
        if we > limit or we <= start or we < limit - SEARCH_BACK_S:
            continue
        nxt = words[i + 1][0] if i + 1 < len(words) else float("inf")
        gap = nxt - we
        if best is None or gap >= best[0]:
            best = (gap, we)
    if best is not None:
        gap, we = best
        return min(limit, we + min(PAD_S, max(0.0, gap) / 2))
    inside = next((ws for ws, we in words if ws < limit < we), None)
    if inside is not None and inside > start:
        return inside  # a single long word over the limit: end before it
    return limit
