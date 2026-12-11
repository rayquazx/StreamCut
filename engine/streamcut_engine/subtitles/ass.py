"""Phrases + style -> ASS script. The same text is burned by ffmpeg (libass) and
drawn by JASSUB (libass in WebAssembly) in the editor, so preview == export.

Animations are expressed as one event per phrase state (which word is spoken
now) instead of fragile timing tags: simple for libass, exact across cuts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..schemas import Cue, OverlayBox, ProgressBar, SubtitleStyle
from .cues import line_break, max_chars
from .timemap import TimeMap

PER_WORD = {"highlight", "pop", "word", "bounce"}
HOOK_SCALE = 1.15  # the hook title is a bit larger than the subtitles


@dataclass
class Extras:
    """Overlays drawn in the same ASS as the subtitles (so the editor shows exactly what is exported)."""

    hook_text: str | None = None
    hook_box: OverlayBox | None = None
    hook_until: float = 3.0  # output seconds
    progress: ProgressBar | None = None
    duration: float = 0.0  # output duration of the clip (the bar fills over it)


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


def _style_line(name: str, font: str, size: int, primary: str, secondary: str, outline_c: str, back_c: str,
                bold: bool, italic: bool, border_style: int, outline: float, shadow: float, align: int,
                ml: int, mr: int) -> str:
    fields = [
        name, font, str(size), primary, secondary, outline_c, back_c,
        "-1" if bold else "0", "-1" if italic else "0", "0", "0", "100", "100", "0", "0",
        str(border_style), str(outline), str(shadow), str(align), str(ml), str(mr), "0", "1",
    ]
    return "Style: " + ",".join(fields)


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
    hook_fs = int(round(fs * HOOK_SCALE))
    styles = [
        _style_line("Default", style.font, fs, primary, secondary, outline_c, back_c, style.bold, style.italic,
                    border_style, outline, shadow, 5, ml, mr),
        # white text on a dark box: readable over any frame and with any subtitle style
        _style_line("Hook", style.font, hook_fs, ass_color("#FFFFFF"), ass_color("#FFFFFF"),
                    ass_color("#000000", 0x30), ass_color("#000000", 0x30), True, False, 3,
                    round(hook_fs * 0.22, 1), 0, 5, 0, 0),
        _style_line("Bar", style.font, 20, ass_color("#FFFFFF"), ass_color("#FFFFFF"), ass_color("#000000"),
                    ass_color("#000000"), False, False, 1, 0, 0, 7, 0, 0),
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
        *styles,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])


def _words(cue: Cue, style: SubtitleStyle) -> list[str]:
    return [escape(w.w.upper() if style.uppercase else w.w) for w in cue.words]


def _join(parts: list[str], brk: int | None) -> str:
    """Words joined by spaces; a hard line break (\\N) before word `brk`."""
    if not brk:
        return " ".join(parts)
    return " ".join(parts[:brk]) + "\\N" + " ".join(parts[brk:])


def _state_text(cue: Cue, style: SubtitleStyle, current: int, first: bool, brk: int | None = None) -> str:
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
    return _join(parts, brk)


def _karaoke_text(cue: Cue, style: SubtitleStyle, piece_start: float, to_out: Callable[[float], float],
                  brk: int | None = None) -> str:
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
    return _join(parts, brk)


HOOK_MIN_SCALE = 0.55


def hook_lines(text: str, font: float, width: float, uppercase: bool) -> int:
    """Lines a title wraps into at this font size in px (the glyph estimate of cues.max_chars)."""
    per_line = max(4, int(width / (font * (0.56 if uppercase else 0.5))))
    lines, used = 1, 0
    for word in text.split():
        need = len(word) + (1 if used else 0)
        if used and used + need > per_line:
            lines, used = lines + 1, len(word)
        else:
            used += need
    return lines


def hook_scale(text: str, style: SubtitleStyle, box_w: float, box_h: float, frame_h: int) -> float:
    """Font scale (HOOK_MIN_SCALE..1) so the wrapped title fits a box of box_w x box_h px."""
    base = font_px(style, frame_h) * HOOK_SCALE
    scale = 1.0
    while scale > HOOK_MIN_SCALE:
        fs = base * scale
        pad = fs * 0.22 * 2  # the dark box around the text
        if hook_lines(text, fs, box_w - pad, style.uppercase) * fs * 1.2 + pad <= box_h:
            break
        scale = round(scale - 0.05, 2)
    return max(scale, HOOK_MIN_SCALE)


def _hook_event(text: str, box: OverlayBox | None, style: SubtitleStyle, until: float, w: int, h: int) -> str:
    box = box or OverlayBox(x=8, y=30, w=84)
    ml = max(0, int(box.x / 100 * w))
    mr = max(0, int(w - (box.x + box.w) / 100 * w))
    cx = int(round((box.x + box.w / 2) / 100 * w))
    body = escape(text.upper() if style.uppercase else text)
    if box.h > 0:  # a box with a height (Fit: the band above the video): the title is centred in it and shrunk to fit
        bw, bh = box.w / 100 * w, box.h / 100 * h
        s = int(round(hook_scale(text, style, bw, bh, h) * 100))
        cy = int(round(box.y / 100 * h + bh / 2))
        tags = f"\\pos({cx},{cy})" + (f"\\fscx{s}\\fscy{s}" if s < 100 else "") + "\\fad(150,250)"
        return f"Dialogue: 1,{ass_time(0)},{ass_time(until)},Hook,,{ml},{mr},0,,{{{tags}}}{body}"
    cy = int(round(box.y / 100 * h + font_px(style, h) * HOOK_SCALE))  # box top + about one line
    return f"Dialogue: 1,{ass_time(0)},{ass_time(until)},Hook,,{ml},{mr},0,,{{\\pos({cx},{cy})\\fad(150,250)}}{body}"


def _progress_event(bar: ProgressBar, duration: float, w: int, h: int) -> str:
    """A rectangle whose clip grows from 0 to the full width over the clip (libass animates \\clip)."""
    bh = max(2, int(round(bar.height / 100 * h)))
    y0 = 0 if bar.position == "top" else h - bh
    ms = int(round(duration * 1000))
    tags = (f"\\an7\\pos(0,{y0})\\c{_inline(bar.color)}\\clip(0,{y0},0,{y0 + bh})"
            f"\\t(0,{ms},\\clip(0,{y0},{w},{y0 + bh}))\\p1")
    shape = f"m 0 0 l {w} 0 {w} {bh} 0 {bh}"
    return f"Dialogue: 2,{ass_time(0)},{ass_time(duration)},Bar,,0,0,0,,{{{tags}}}{shape}{{\\p0}}"


def build_ass(cues: list[Cue], style: SubtitleStyle, box: OverlayBox | None, w: int, h: int, tmap: TimeMap,
              extras: Extras | None = None) -> str:
    cx, cy, ml, mr = anchor(box, style, w, h)
    chars = max_chars(style, w, h, (box.w if box is not None else 84) / 100)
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
        brk = line_break([sw.w for sw in cue.words], style, chars)
        if anim in PER_WORD:
            # states in source time: before the first word, then from each word start to the next
            bounds = [cue.start] + [max(w.s, cue.start) for w in cue.words] + [cue.end]
            for k in range(-1, len(cue.words)):
                a, b = bounds[k + 1], bounds[k + 2]
                if b <= a or (anim == "word" and k < 0):
                    continue
                for j, (oa, ob) in enumerate(tmap.visible(a, b)):
                    first = j == 0
                    text = _state_text(cue, style, k, first, brk)
                    if anim == "bounce" and first and a <= cue.start + 1e-6:
                        text = "{\\fscx70\\fscy70\\t(0,110,\\fscx108\\fscy108)\\t(110,190,\\fscx100\\fscy100)}" + text
                    event(oa, ob, text)
        elif anim == "karaoke":
            for oa, ob in tmap.visible(cue.start, cue.end):
                event(oa, ob, _karaoke_text(cue, style, oa, tmap.to_out, brk))
        else:
            for oa, ob in tmap.visible(cue.start, cue.end):
                event(oa, ob, _state_text(cue, style, -1, False, brk))
    if extras and extras.hook_text and extras.hook_text.strip() and extras.hook_until > 0:
        lines.append(_hook_event(extras.hook_text.strip(), extras.hook_box, style, extras.hook_until, w, h))
    if extras and extras.progress and extras.progress.enabled and extras.duration > 0:
        lines.append(_progress_event(extras.progress, extras.duration, w, h))
    return "\n".join(lines) + "\n"
