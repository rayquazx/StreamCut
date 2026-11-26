"""Phrases + style -> ASS script. The same text is burned by ffmpeg (libass) and
drawn by JASSUB (libass in WebAssembly) in the editor, so preview == export.

Animations are expressed as one event per phrase state (which word is spoken
now) instead of fragile timing tags: simple for libass, exact across cuts.
"""

from __future__ import annotations

from collections.abc import Callable

from ..schemas import Cue, OverlayBox, SubtitleStyle
from .timemap import TimeMap

PER_WORD = {"highlight", "pop", "word", "bounce"}


def ass_color(hex_color: str, alpha: int = 0) -> str:
    """#RRGGBB -> &HAABBGGRR."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _inline(hex_color: str) -> str:
    return "&H" + ass_color(hex_color)[4:] + "&"  # &HBBGGRR&


def ass_time(t: float) -> str:
    cs = max(0, int(round(t * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def font_px(style: SubtitleStyle, frame_h: int) -> int:
    return max(8, int(round(style.size / 100 * frame_h)))


def anchor(box: OverlayBox | None, style: SubtitleStyle, w: int, h: int) -> tuple[int, int, int, int]:
    """(x, y) of the phrase centre and left/right margins (the wrap width) in output px."""
    if box is None:
        box = OverlayBox(x=8, y=52, w=84, h=9)
    bh = box.h or style.size * 1.6
    cx = (box.x + box.w / 2) / 100 * w
    cy = (box.y + bh / 2) / 100 * h
    ml = max(0, int(box.x / 100 * w))
    mr = max(0, int(w - (box.x + box.w) / 100 * w))
    return int(round(cx)), int(round(cy)), ml, mr


def header(style: SubtitleStyle, w: int, h: int, ml: int, mr: int) -> str:
    fs = font_px(style, h)
    outline = round(style.outline / 100 * fs, 1)
    shadow = round(style.shadow / 100 * fs, 1)
    karaoke = style.animation == "karaoke"
    primary = ass_color(style.accent_color if karaoke else style.color)
    secondary = ass_color(style.color)
    if style.box:
        outline_c, back_c, border_style = ass_color(style.box_color), ass_color(style.box_color), 3
    else:
        outline_c, back_c, border_style = ass_color(style.outline_color), ass_color(style.shadow_color, 0x60), 1
    fields = [
        "Default", style.font, str(fs), primary, secondary, outline_c, back_c,
        "-1" if style.bold else "0", "-1" if style.italic else "0", "0", "0", "100", "100", "0", "0",
        str(border_style), str(outline), str(shadow), "5", str(ml), str(mr), "0", "1",
    ]
    return "\n".join([
        "[Script Info]",
        "; StreamCut subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {w}",
        f"PlayResY: {h}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: None",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        "Style: " + ",".join(fields),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])


def _words(cue: Cue, style: SubtitleStyle) -> list[str]:
    return [escape(w.w.upper() if style.uppercase else w.w) for w in cue.words]


def _state_text(cue: Cue, style: SubtitleStyle, current: int, first: bool) -> str:
    """Phrase text for the state where word `current` is being spoken (-1 = none yet)."""
    base, acc = _inline(style.color), _inline(style.accent_color)
    texts = _words(cue, style)
    parts: list[str] = []
    anim = style.animation
    for i, (word, sw) in enumerate(zip(texts, cue.words)):
        tags: list[str] = []
        colored = sw.accent or (i == current and anim in PER_WORD and anim != "word")
        if colored:
            tags.append(f"\\c{acc}")
        if anim == "word" and i > current:
            tags.append("\\alpha&HFF&")  # keeps its place: no reflow when it appears
        if anim == "pop" and i == current and first:
            tags.append("\\fscx122\\fscy122\\t(0,140,\\fscx100\\fscy100)")
        if tags:
            reset = [f"\\c{base}"] if colored else []
            if anim == "word" and i > current:
                reset.append("\\alpha&H00&")
            if anim == "pop" and i == current and first:
                reset.append("\\fscx100\\fscy100")
            parts.append("{" + "".join(tags) + "}" + word + "{" + "".join(reset) + "}")
        else:
            parts.append(word)
    return " ".join(parts)


def _karaoke_text(cue: Cue, style: SubtitleStyle, piece_start: float, to_out: Callable[[float], float]) -> str:
    texts = _words(cue, style)
    t = piece_start
    parts: list[str] = []
    acc_inline, base_inline = _inline(style.accent_color), _inline(style.color)
    for word, sw in zip(texts, cue.words):
        ws, we = to_out(sw.s), to_out(sw.e)
        gap = max(0.0, ws - t)
        dur = max(0.0, we - max(ws, t))
        tag = f"{{\\k{int(round(gap * 100))}}}" if gap >= 0.01 else ""
        # the accent word is coloured even before it is sung
        if sw.accent:
            parts.append(f"{tag}{{\\kf{int(round(dur * 100))}\\2c{acc_inline}}}{word}{{\\2c{base_inline}}}")
        else:
            parts.append(f"{tag}{{\\kf{int(round(dur * 100))}}}{word}")
        t = max(t, we)
    return " ".join(parts)


def build_ass(cues: list[Cue], style: SubtitleStyle, box: OverlayBox | None, w: int, h: int, tmap: TimeMap) -> str:
    cx, cy, ml, mr = anchor(box, style, w, h)
    fs = font_px(style, h)
    lead = f"\\pos({cx},{cy})"
    if style.glow:
        lead += f"\\blur{round(style.glow / 100 * fs, 1)}"
    lines = [header(style, w, h, ml, mr)]

    def event(a: float, b: float, text: str) -> None:
        if b - a >= 0.01:
            lines.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Default,,0,0,0,,{{{lead}}}{text}")

    for cue in sorted(cues, key=lambda c: c.start):
        if not cue.words:
            continue
        anim = style.animation
        if anim in PER_WORD:
            # states in source time: before the first word, then from each word start to the next
            bounds = [cue.start] + [max(w.s, cue.start) for w in cue.words] + [cue.end]
            for k in range(-1, len(cue.words)):
                a, b = bounds[k + 1], bounds[k + 2]
                if b <= a or (anim == "word" and k < 0):
                    continue
                for j, (oa, ob) in enumerate(tmap.visible(a, b)):
                    first = j == 0
                    text = _state_text(cue, style, k, first)
                    if anim == "bounce" and first and a <= cue.start + 1e-6:
                        text = "{\\fscx70\\fscy70\\t(0,110,\\fscx108\\fscy108)\\t(110,190,\\fscx100\\fscy100)}" + text
                    event(oa, ob, text)
        elif anim == "karaoke":
            for oa, ob in tmap.visible(cue.start, cue.end):
                event(oa, ob, _karaoke_text(cue, style, oa, tmap.to_out))
        else:
            for oa, ob in tmap.visible(cue.start, cue.end):
                event(oa, ob, _state_text(cue, style, -1, False))
    return "\n".join(lines) + "\n"
