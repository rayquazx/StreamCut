"""Transcript words -> on-screen phrases of 2-4 words with one accent word."""

from __future__ import annotations

import re
from typing import Any

from ..analysis.config import Lexicon, merged_lexicons, tokenize
from ..schemas import Cue, SubtitleStyle, SubWord

_SENTENCE_END = re.compile(r"[.!?…]$")
_CLAUSE_END = re.compile(r"[,;:—–-]$")
_LETTERS = re.compile(r"[^\w]+", re.UNICODE)


def clip_words(segments: list[dict[str, Any]], start: float, end: float) -> list[SubWord]:
    """Words of the transcript inside [start, end] (a word counts if its middle is inside)."""
    out: list[SubWord] = []
    for seg in segments:
        if seg.get("e", 0) < start or seg.get("s", 0) > end:
            continue
        for w in seg.get("words") or []:
            text = str(w.get("w", "")).strip()
            s, e = float(w["s"]), float(w["e"])
            if not text or not (start <= (s + e) / 2 <= end):
                continue
            out.append(SubWord(w=text, s=max(s, start), e=min(max(e, s + 0.05), end)))
    return out


def max_chars(style: SubtitleStyle, frame_w: int, frame_h: int, line_width: float) -> int:
    """How many characters fit on one line (rough average glyph width)."""
    font_px = style.size / 100 * frame_h
    glyph = font_px * (0.68 if style.uppercase else 0.58)
    return max(8, int(line_width * frame_w / glyph))


def group(
    words: list[SubWord], words_per_line: int, chars: int, *, max_pause: float = 0.35, hold: float = 0.4,
    min_duration: float = 0.5, clip_end: float | None = None,
) -> list[Cue]:
    """Split words into phrases: at long pauses, sentence ends, the word limit and the line width."""
    phrases: list[list[SubWord]] = []
    cur: list[SubWord] = []
    for i, w in enumerate(words):
        if cur:
            prev = cur[-1]
            text_len = sum(len(x.w) + 1 for x in cur) + len(w.w)
            if (
                len(cur) >= words_per_line
                or w.s - prev.e > max_pause
                or _SENTENCE_END.search(prev.w)
                or (_CLAUSE_END.search(prev.w) and len(cur) >= 2)
                or text_len > chars
            ):
                phrases.append(cur)
                cur = []
        cur.append(w)
    if cur:
        phrases.append(cur)

    cues: list[Cue] = []
    for i, ph in enumerate(phrases):
        start = ph[0].s
        nxt = phrases[i + 1][0].s if i + 1 < len(phrases) else (clip_end if clip_end is not None else ph[-1].e + hold)
        end = min(ph[-1].e + hold, nxt)
        end = max(end, min(start + min_duration, nxt))
        cues.append(Cue(id=f"c{i}-{int(round(start * 100))}", start=round(start, 3), end=round(end, 3),
                        words=[w.model_copy() for w in ph]))
    return cues


def _bare(word: str) -> str:
    return _LETTERS.sub("", word)


def mark_accents(cues: list[Cue], lexicons: dict[str, Lexicon] | None = None) -> list[Cue]:
    """One accent word per phrase: an emotional / swear word if any, else the longest (5+ letters)."""
    lex = merged_lexicons() if lexicons is None else lexicons
    for cue in cues:
        if any(w.accent for w in cue.words):
            first = next(i for i, w in enumerate(cue.words) if w.accent)
            for i, w in enumerate(cue.words):
                w.accent = i == first
            continue
        pick = None
        for i, w in enumerate(cue.words):
            toks = tokenize(w.w)
            if toks and any(l.matches(toks[0]) for l in lex.values()):
                pick = i
                break
        if pick is None:
            lengths = [len(_bare(w.w)) for w in cue.words]
            best = max(range(len(lengths)), key=lambda i: lengths[i]) if lengths else None
            if best is not None and lengths[best] >= 5 and len(cue.words) > 1:
                pick = best
        if pick is not None:
            cue.words[pick].accent = True
    return cues


def build_cues(segments: list[dict[str, Any]], start: float, end: float, style: SubtitleStyle,
               frame_w: int, frame_h: int, cfg: dict[str, Any]) -> list[Cue]:
    words = clip_words(segments, start, end)
    cues = group(
        words, style.words_per_line, max_chars(style, frame_w, frame_h, float(cfg.get("max_line_width", 0.84))),
        max_pause=float(cfg.get("max_pause_s", 0.35)), hold=float(cfg.get("hold_s", 0.4)),
        min_duration=float(cfg.get("min_duration_s", 0.5)), clip_end=end,
    )
    return mark_accents(cues)


def regroup(cues: list[Cue], style: SubtitleStyle, frame_w: int, frame_h: int, cfg: dict[str, Any],
            clip_end: float) -> list[Cue]:
    """Re-split edited phrases with a new words-per-line value, keeping word text, timing and accents."""
    words = [w for c in sorted(cues, key=lambda c: c.start) for w in c.words]
    out = group(
        words, style.words_per_line, max_chars(style, frame_w, frame_h, float(cfg.get("max_line_width", 0.84))),
        max_pause=float(cfg.get("max_pause_s", 0.35)), hold=float(cfg.get("hold_s", 0.4)),
        min_duration=float(cfg.get("min_duration_s", 0.5)), clip_end=clip_end,
    )
    return mark_accents(out)
