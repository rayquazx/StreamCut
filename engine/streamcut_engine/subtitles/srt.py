"""Phrases -> SubRip (.srt) in output time, next to an exported clip.

The same phrases and time map as the burned-in ASS: a cut inside a phrase gives two
entries, a two-line phrase breaks where the picture breaks it. Text keeps its original
case (platform captions and search), not the style's caps.
"""

from __future__ import annotations

from ..schemas import Cue, OverlayBox, SubtitleStyle
from .cues import line_break, max_chars
from .timemap import TimeMap


def srt_time(t: float) -> str:
    ms = max(0, int(round(t * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(cues: list[Cue], style: SubtitleStyle, box: OverlayBox | None, w: int, h: int, tmap: TimeMap) -> str:
    chars = max_chars(style, w, h, (box.w if box is not None else 84) / 100)
    entries: list[str] = []
    for cue in sorted(cues, key=lambda c: c.start):
        words = [sw.w.replace("\n", " ").strip() for sw in cue.words if sw.w.strip()]
        if not words:
            continue
        brk = line_break(words, style, chars)
        text = " ".join(words) if not brk else " ".join(words[:brk]) + "\n" + " ".join(words[brk:])
        for a, b in tmap.visible(cue.start, cue.end):
            if b - a < 0.01:
                continue
            entries.append(f"{len(entries) + 1}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n")
    return "\n".join(entries)
