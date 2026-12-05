"""Synthetic sources + measurements for the 16:9 -> 9:16 geometry (used by tests and by
`python -m tests.geometry_lab <out dir>`, which also writes comparison frames).

Sources are drawn in *display* space (what the viewer must see): a red disk in the centre, blue
disks left/right, a grid on a colour gradient without any black. Anamorphic sources store the frame
squeezed (SAR != 1), rotated sources store it turned with a display-matrix rotation.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from streamcut_engine.media.tools import NO_WINDOW, require_tool


@dataclass(frozen=True)
class Source:
    name: str
    display_w: int
    display_h: int
    storage_w: int  # coded size in the file
    storage_h: int
    sar: tuple[int, int] = (1, 1)
    rotation: int = 0  # display-matrix rotation stored in the file


SOURCES = [
    Source("1080p", 1920, 1080, 1920, 1080),
    Source("720p", 1280, 720, 1280, 720),
    Source("4k", 3840, 2160, 3840, 2160),
    Source("anamorphic_1440x1080_sar4-3", 1920, 1080, 1440, 1080, (4, 3)),
    Source("odd_1366x768", 1366, 768, 1366, 768),
    Source("rotated_phone", 1080, 1920, 1920, 1080, rotation=90),
]


def display_frame(w: int, h: int) -> np.ndarray:
    """RGB frame as the viewer should see it (no pure black anywhere)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.empty((h, w, 3), np.float32)
    img[..., 0] = 60 + 120 * xx / w
    img[..., 1] = 90 + 100 * yy / h
    img[..., 2] = 150 - 60 * xx / w
    step = max(8, min(w, h) // 10)
    img[(xx % step) < 2] = 235
    img[(yy % step) < 2] = 235
    r, rb = min(w, h) * 0.18, min(w, h) * 0.1  # blue disks small and near the edges: never touch the red one
    for cx, rad, color in ((w * 0.5, r, (230, 30, 30)), (w * 0.12, rb, (30, 60, 230)), (w * 0.88, rb, (30, 60, 230))):
        img[(xx - cx) ** 2 + (yy - h * 0.5) ** 2 <= rad * rad] = color
    return np.clip(img, 0, 255).astype(np.uint8)


def make_source(src: Source, folder: Path, seconds: float = 2.0) -> Path:
    """Encode the source file (H.264, 30 fps)."""
    out = folder / f"{src.name}.mp4"
    if out.is_file():
        return out
    ffmpeg = require_tool("ffmpeg")
    disp = display_frame(src.display_w, src.display_h)
    if src.rotation in (90, 270):
        # the file stores the frame turned; the player turns it back using the display matrix
        stored = np.rot90(disp, k=1 if src.rotation == 90 else -1)
    else:
        stored = disp
    if (stored.shape[1], stored.shape[0]) != (src.storage_w, src.storage_h):
        # anamorphic: squeeze horizontally into the coded width
        stored = _resize(stored, src.storage_w, src.storage_h)
    tmp = folder / f"{src.name}.raw.mp4"
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{src.storage_w}x{src.storage_h}", "-r", "30", "-i", "-",
           "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p"]
    if src.sar != (1, 1):
        cmd += ["-vf", f"setsar={src.sar[0]}/{src.sar[1]}"]
    frames = int(seconds * 30)
    data = stored.tobytes() * frames
    subprocess.run([*cmd, str(tmp)], input=data, check=True, creationflags=NO_WINDOW)
    if src.rotation:
        subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                        "-display_rotation:v:0", str(-src.rotation if src.rotation == 90 else 360 - src.rotation),
                        "-i", str(tmp), "-c", "copy", str(out)], check=True, creationflags=NO_WINDOW)
        tmp.unlink()
    else:
        tmp.replace(out)
    return out


def _resize(img: np.ndarray, w: int, h: int) -> np.ndarray:
    ys = (np.arange(h) * img.shape[0] / h).astype(int)
    xs = (np.arange(w) * img.shape[1] / w).astype(int)
    return img[ys][:, xs]


def read_frame(path: Path, at: float = 0.5) -> np.ndarray:
    """First frame at `at` s as RGB (decoded like a player: rotation and SAR are NOT applied to the pixels)."""
    ffprobe, ffmpeg = require_tool("ffprobe"), require_tool("ffmpeg")
    wh = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0", str(path)], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    w, h = (int(v) for v in wh.strip().split(",")[:2])
    raw = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-noautorotate", "-ss", str(at),
                          "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def read_image(path: Path) -> np.ndarray:
    ffmpeg = require_tool("ffmpeg")
    ffprobe = require_tool("ffprobe")
    wh = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                        capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    w, h = (int(v) for v in wh.strip().split(",")[:2])
    raw = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True,
                         creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def disk(img: np.ndarray) -> tuple[float, float, float, float] | None:
    """Red disk: (centre x, centre y, width, height) in px, measured by continuous runs through its
    centre (a blurred red halo in the background does not count). None if cut by the frame edge."""
    r, g, b = (img[..., i].astype(int) for i in range(3))
    mask = (r > 170) & (g < 90) & (b < 90)
    if mask.sum() < 50:
        return None
    ys, xs = np.nonzero(mask)
    cy, cx = int(np.median(ys)), int(np.median(xs))
    if not mask[cy, cx]:
        return None

    def run(line: np.ndarray, i: int) -> tuple[int, int] | None:
        lo = i
        while lo > 0 and line[lo - 1]:
            lo -= 1
        hi = i
        while hi < len(line) - 1 and line[hi + 1]:
            hi += 1
        if lo == 0 or hi == len(line) - 1:
            return None  # touches the edge: cut, not measurable
        return lo, hi

    row, col = run(mask[cy], cx), run(mask[:, cx], cy)
    if row is None or col is None:
        return None
    return (row[0] + row[1]) / 2, (col[0] + col[1]) / 2, row[1] - row[0] + 1, col[1] - col[0] + 1


def disk_aspect(img: np.ndarray) -> float | None:
    """Width / height of the red disk (1.0 = round)."""
    d = disk(img)
    return None if d is None else d[2] / d[3]


def black_bars(img: np.ndarray, thr: int = 20) -> dict[str, int]:
    """How many full rows/columns at each edge are (near) black."""
    dark = img.max(axis=2) < thr
    rows, cols = dark.all(axis=1), dark.all(axis=0)

    def run(a: np.ndarray) -> int:
        n = 0
        for v in a:
            if not v:
                break
            n += 1
        return n

    return {"top": run(rows), "bottom": run(rows[::-1]), "left": run(cols), "right": run(cols[::-1])}


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        b = _resize(b, a.shape[1], a.shape[0])
    mse = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if mse == 0 else float(10 * np.log10(255 * 255 / mse))


def probe_out(path: Path) -> dict[str, str]:
    ffprobe = require_tool("ffprobe")
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,sample_aspect_ratio,pix_fmt,r_frame_rate", "-of", "default=nw=1", str(path)],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    return dict(line.split("=", 1) for line in out.strip().splitlines() if "=" in line)


# --- cases: every layout / fill / crop mode / format ------------------------------------------

@dataclass(frozen=True)
class Case:
    name: str
    out: tuple[int, int]
    layout: str = "clean"
    clip: dict | None = None
    background: str = "blur"  # blur | color


CASES = [
    Case("crop-centre", (1080, 1920), clip={"fill": "crop", "crop_mode": "center"}),
    Case("crop-manual-left", (1080, 1920), clip={"fill": "crop", "crop_mode": "manual", "manual_x": 0.2}),
    Case("crop-manual-zoom1.5", (1080, 1920), clip={"fill": "crop", "crop_mode": "manual", "zoom": 1.5}),
    Case("crop-sharpen", (1080, 1920), clip={"fill": "crop", "crop_mode": "center", "sharpen": True}),
    Case("fit-blur", (1080, 1920), clip={"fill": "fit"}),
    Case("fit-colour", (1080, 1920), clip={"fill": "fit"}, background="color"),
    Case("fit-zoom1.3-top", (1080, 1920), clip={"fill": "fit", "fit_zoom": 1.3, "fit_y": 0.2}),
    Case("split-webcam-top", (1080, 1920), "split",
         {"fill": "crop", "crop_mode": "center", "split": {"ratio": 0.4, "face_on_top": True},
          "second": {"kind": "facecam", "region": {"x": 0.08, "y": 0.3, "w": 0.2, "h": 0.4}}}),
    Case("split-no-webcam", (1080, 1920), "split", {"fill": "crop", "crop_mode": "center"}),
    Case("pip-border-rounded", (1080, 1920), "pip",
         {"fill": "crop", "crop_mode": "center", "pip": {"corner": "br", "size": 36, "margin": 4, "border": True, "rounded": True},
          "second": {"kind": "facecam", "region": {"x": 0.08, "y": 0.3, "w": 0.2, "h": 0.4}}}),
    Case("square-crop", (1080, 1080), clip={"fill": "crop", "crop_mode": "center"}),
    Case("wide-crop", (1920, 1080), clip={"fill": "crop", "crop_mode": "center"}),
    Case("wide-fit", (1920, 1080), clip={"fill": "fit"}),
]


def run_case(src: Source, case: Case, video: Path, folder: Path) -> dict:
    """Preview (scaled-down export frame) + export of one case; measurements and a comparison sheet."""
    import threading

    from streamcut_engine.composition import geometry as geo
    from streamcut_engine.composition.render import BackgroundInput, RenderSpec, render_clip, render_preview
    from streamcut_engine.schemas import ClipComposition, LayoutKind

    sg = geo.probe_source(video)
    W, H = case.out
    pw = 540 if W <= H else 960
    ph = geo.even(pw * H / W)
    bg = BackgroundInput("color", color="0x203040") if case.background == "color" else BackgroundInput("blur")
    clip = ClipComposition(**(case.clip or {}))
    base = dict(video=video, start=0.0, end=1.5, src_w=sg.width, src_h=sg.height, sar=sg.sar, out_w=W, out_h=H,
                layout=LayoutKind(case.layout), clip=clip, background=bg, has_audio=False)
    cancel = threading.Event()
    stem = f"{src.name}__{case.name}"
    prev = render_preview(RenderSpec(**base, scale_to=(pw, ph)), 0.5, folder / f"{stem}.preview.jpg", cancel)
    exp = render_clip(RenderSpec(**base), folder / f"{stem}.export.mp4", cancel, crf=16)
    info = probe_out(exp)
    frame = read_frame(exp, 0.5)
    small = folder / f"{stem}.export-small.png"
    ffmpeg = require_tool("ffmpeg")
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", "0.5", "-i", str(exp), "-frames:v", "1",
                    "-vf", f"scale={pw}:{ph}:flags=lanczos", str(small)], check=True, creationflags=NO_WINDOW)
    sheet = folder / f"{stem}.png"  # left: preview, right: export (same size)
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(prev), "-i", str(small),
                    "-filter_complex", "[0:v][1:v]hstack=2", str(sheet)], check=True, creationflags=NO_WINDOW)
    pv, ex = read_image(prev), read_image(small)
    plan = geo.plan(sg, W, H, LayoutKind(case.layout), clip, None)
    fg = plan.main.fg  # measure the video itself, not a blurred copy of it in the background

    def inside(img: np.ndarray, k: float) -> np.ndarray:
        return img[int(fg.y * k):int((fg.y + fg.h) * k), int(fg.x * k):int((fg.x + fg.w) * k)]

    dp, de = disk(inside(pv, pw / W)), disk(inside(ex, pw / W))
    d_full = disk(inside(frame, 1.0))
    small.unlink(missing_ok=True)
    return {
        "source": src.name, "case": case.name,
        "size": f"{info['width']}x{info['height']}", "size_ok": (int(info["width"]), int(info["height"])) == (W, H),
        "sar": info.get("sample_aspect_ratio"),
        "disk_aspect": None if d_full is None else round(d_full[2] / d_full[3], 3),
        "bars": black_bars(frame),
        "psnr_preview_export": round(psnr(pv, ex), 1),
        "disk_shift_px": None if dp is None or de is None else round(max(abs(dp[0] - de[0]), abs(dp[1] - de[1])), 2),
        "upscale": plan.main.upscale,
        "notices": [c for c, _ in plan.notices],
        "sheet": sheet.name,
    }


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    src_dir = out / "_sources"
    src_dir.mkdir(exist_ok=True)
    rows = []
    for src in SOURCES:
        video = make_source(src, src_dir)
        for case in CASES:
            r = run_case(src, case, video, out)
            rows.append(r)
            bars = r["bars"]
            print(f"{src.name:28} {case.name:20} {r['size']:9} round={r['disk_aspect']!s:6} "
                  f"bars={bars['top']},{bars['bottom']},{bars['left']},{bars['right']} "
                  f"prev~exp psnr={r['psnr_preview_export']:5} shift={r['disk_shift_px']!s:5} up={r['upscale']} {r['notices']}")
    for f in out.glob("*.export.mp4"):
        f.unlink()
    for f in out.glob("*.preview.jpg"):
        f.unlink()
    lines = ["| Источник | Режим | Размер | Круг (ш/в) | Чёрные полосы (в,н,л,п) | PSNR превью↔экспорт, дБ | Сдвиг круга, px | Апскейл | Предупреждения | Кадр |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        b = r["bars"]
        lines.append(f"| {r['source']} | {r['case']} | {r['size']} | {r['disk_aspect'] if r['disk_aspect'] is not None else '— (не в кадре)'} "
                     f"| {b['top']},{b['bottom']},{b['left']},{b['right']} | {r['psnr_preview_export']} "
                     f"| {r['disk_shift_px'] if r['disk_shift_px'] is not None else '—'} | ×{r['upscale']} | {', '.join(r['notices']) or '—'} "
                     f"| [{r['sheet']}]({r['sheet']}) |")
    (out / "README.md").write_text(
        "# Геометрия: превью ↔ экспорт\n\nКаждая картинка: **слева превью** (кадр экспорта, уменьшенный в конце графа), "
        "**справа кадр экспорта** 1080×1920 / 1080×1080 / 1920×1080, уменьшенный до того же размера.\n"
        "Источники синтетические: красный круг в центре, синие по бокам, сетка, фон без чёрного.\n\n" + "\n".join(lines) + "\n",
        encoding="utf-8")
    print(f"written {out / 'README.md'}")


if __name__ == "__main__":
    import sys

    main(sys.argv[1] if len(sys.argv) > 1 else "debug-screens")
