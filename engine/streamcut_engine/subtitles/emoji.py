"""Emoji over subtitle phrases by their meaning (config/emoji.yaml, Twemoji PNGs).

An emoji sits centred above its phrase, not inside the line: no glyph metrics are needed,
so the engine computes one position that the export (ffmpeg overlay) and the editor
preview (an HTML image) both use.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..analysis.config import Lexicon, load_yaml, tokenize
from ..errors import EngineError
from ..schemas import Cue, EmojiEvent, EmojiInfo, OverlayBox, SubtitleStyle
from .ass import anchor, font_px
from .cues import line_break, max_chars
from .timemap import TimeMap

EMOJI_FILE = "emoji.yaml"
LINE_HEIGHT = 1.25  # of the font size (libass line spacing with the outline)


def emoji_dir() -> Path:
    env = os.environ.get("STREAMCUT_EMOJI_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "assets" / "emoji"


def file_of(emoji: str) -> str:
    """Twemoji file name: code points in hex joined by '-', without the FE0F variation selector."""
    return "-".join(f"{ord(c):x}" for c in emoji if c != "️") + ".png"


@dataclass(frozen=True)
class Rule:
    emoji: str
    lexicon: Lexicon
    categories: frozenset[str]


def config() -> dict[str, Any]:
    return load_yaml(EMOJI_FILE)


@lru_cache(maxsize=4)
def _rules(key: int) -> tuple[Rule, ...]:
    out = []
    for r in config().get("rules") or []:
        lex = Lexicon.parse("\n".join(str(w) for w in r.get("words") or []))
        out.append(Rule(str(r["emoji"]), lex, frozenset(r.get("categories") or [])))
    return tuple(out)


def rules() -> tuple[Rule, ...]:
    return _rules(hash(repr(config().get("rules"))))


def available() -> list[EmojiInfo]:
    """Emoji of the dictionary that have an image (the cue editor's choices)."""
    seen: dict[str, EmojiInfo] = {}
    for r in rules():
        f = file_of(r.emoji)
        if r.emoji not in seen and (emoji_dir() / f).is_file():
            seen[r.emoji] = EmojiInfo(emoji=r.emoji, file=f)
    return list(seen.values())


def emoji_path(name: str) -> Path:
    path = emoji_dir() / Path(name).name
    if path.suffix.lower() != ".png" or not path.is_file():
        raise EngineError("asset_not_found", f"Emoji {name} not found", 404)
    return path


def match(cue: Cue, category: str | None) -> str | None:
    """Emoji of the phrase's first word that hits a rule (rules in file order break ties)."""
    tokens = [t for w in cue.words for t in tokenize(w.w)]
    best: tuple[int, int, str] | None = None
    for order, r in enumerate(rules()):
        if r.categories and category not in r.categories:
            continue
        hits = r.lexicon.match_positions(tokens)
        if hits and (best is None or (min(hits), order) < best[:2]):
            best = (min(hits), order, r.emoji)
    return best[2] if best else None


def assign(cues: list[Cue], category: str | None) -> list[Cue]:
    """Fill automatic emoji (emoji=None): one per phrase, not more often than min_gap_s.

    The user's choices stay: a set emoji is kept (and counts for the gap), "" means none.
    """
    gap = float(config().get("min_gap_s", 2.0))
    have = {file_of(e.emoji) for e in available()}
    out: list[Cue] = []
    last = -1e9
    for cue in sorted(cues, key=lambda c: c.start):
        emoji = cue.emoji
        if emoji is None:
            found = match(cue, category)
            emoji = found if found and file_of(found) in have and cue.start - last >= gap else ""
        if emoji:
            last = cue.start
        out.append(cue.model_copy(update={"emoji": emoji}))
    return out


@dataclass(frozen=True)
class Placed:
    start: float  # output seconds
    end: float
    emoji: str
    path: Path
    x: int  # centre, output px
    y: int
    size: int  # px (square)


def place(cues: list[Cue], style: SubtitleStyle, box: OverlayBox | None, w: int, h: int, tmap: TimeMap) -> list[Placed]:
    """Where and when each phrase's emoji is shown: centred above the (1 or 2 line) phrase."""
    cfg = config()
    cx, cy, _, _ = anchor(box, style, w, h)
    fs = font_px(style, h)
    size = max(16, int(round(fs * float(cfg.get("size", 1.5)) / 2)) * 2)
    chars = max_chars(style, w, h, (box.w if box is not None else 84) / 100)
    limit = int(cfg.get("max_events", 30))
    out: list[Placed] = []
    for cue in sorted(cues, key=lambda c: c.start):
        if not cue.emoji:
            continue
        path = emoji_dir() / file_of(cue.emoji)
        if not path.is_file():
            continue
        lines = 2 if line_break([sw.w for sw in cue.words], style, chars) else 1
        top = cy - lines * fs * LINE_HEIGHT / 2
        y = int(round(max(size / 2, top - size / 2 - fs * 0.1)))
        for a, b in tmap.visible(cue.start, cue.end):
            if len(out) >= limit:
                return out
            out.append(Placed(round(a, 3), round(b, 3), cue.emoji, path, cx, y, size))
    return out


def events(placed: list[Placed], w: int, h: int) -> list[EmojiEvent]:
    return [EmojiEvent(start=p.start, end=p.end, emoji=p.emoji, file=p.path.name, x=round(p.x / w * 100, 3),
                       y=round(p.y / h * 100, 3), size=round(p.size / h * 100, 3)) for p in placed]
