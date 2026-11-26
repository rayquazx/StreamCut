"""Keyframes -> face track -> smooth crop centre trajectory."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

from ..errors import EngineError
from ..media.ffmpeg import Cancelled
from ..media.tools import NO_WINDOW, require_tool
from ..schemas import CropPoint, CropTrack, RelRect
from .faces import Face, FaceDetector

FRAME_WIDTH = 640


def keyframes(video: Path, start: float, end: float, every_s: float, src_w: int, src_h: int,
              cancel: threading.Event) -> Iterator[tuple[float, np.ndarray]]:
    """(seconds from start, RGB frame 640 px wide) every `every_s` seconds."""
    w = FRAME_WIDTH
    h = max(2, int(round(src_h * w / src_w / 2)) * 2)
    cmd = [
        require_tool("ffmpeg"), "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
        "-i", str(video), "-vf", f"fps=1/{every_s},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    size = w * h * 3
    i = 0
    try:
        assert proc.stdout is not None
        while True:
            if cancel.is_set():
                raise Cancelled()
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield i * every_s, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        proc.kill()
        proc.wait()
    if i == 0:
        raise EngineError("ffmpeg_failed", "No frames could be read from the clip", 500)


def _clusters(dets: list[list[Face]], match: float) -> list[list[tuple[int, Face]]]:
    """Group detections across keyframes into tracks by centre proximity."""
    tracks: list[list[tuple[int, Face]]] = []
    for k, faces in enumerate(dets):
        for f in faces:
            best, best_ratio = None, 1.0
            for tr in tracks:
                last_k, last = tr[-1]
                if last_k == k:
                    continue
                # allowed distance grows with the gap: a face missed for 2 keyframes may have moved twice as far
                ratio = float(np.hypot(f.cx - last.cx, f.cy - last.cy)) / (match * (k - last_k))
                if ratio < best_ratio:
                    best, best_ratio = tr, ratio
            if best is None:
                tracks.append([(k, f)])
            else:
                best.append((k, f))
    return tracks


def _limit_speed(x: np.ndarray, max_step: float) -> np.ndarray:
    """Forward-backward velocity limit: no jerks, symmetric lag."""
    out = x.copy()
    for i in range(1, len(out)):
        out[i] = out[i - 1] + np.clip(out[i] - out[i - 1], -max_step, max_step)
    for i in range(len(out) - 2, -1, -1):
        out[i] = out[i + 1] + np.clip(out[i] - out[i + 1], -max_step, max_step)
    return out


def _simplify(ts: np.ndarray, xs: np.ndarray, ys: np.ndarray, tol: float = 0.004) -> list[int]:
    """Ramer-Douglas-Peucker on (t, x) and (t, y): few points keep the ffmpeg expression short."""
    keep = {0, len(ts) - 1}

    def rdp(a: int, b: int) -> None:
        if b <= a + 1:
            return
        seg = np.arange(a + 1, b)
        frac = (ts[seg] - ts[a]) / max(ts[b] - ts[a], 1e-9)
        err = np.maximum(np.abs(xs[seg] - (xs[a] + frac * (xs[b] - xs[a]))),
                         np.abs(ys[seg] - (ys[a] + frac * (ys[b] - ys[a]))))
        i = int(np.argmax(err))
        if err[i] > tol:
            m = int(seg[i])
            keep.add(m)
            rdp(a, m)
            rdp(m, b)

    rdp(0, len(ts) - 1)
    return sorted(keep)


def build_track(dets: list[list[Face]], every_s: float, cfg: dict[str, Any]) -> CropTrack:
    n = len(dets)
    if n == 0:
        return CropTrack(source="center", points=[CropPoint(t=0, cx=0.5, cy=0.5)], keyframes=0)
    tracks = [t for t in _clusters(dets, float(cfg.get("track_match", 0.08)))
              if len(t) >= max(1, float(cfg.get("min_presence", 0.3)) * n)]
    if not tracks:
        return CropTrack(source="center", points=[CropPoint(t=0, cx=0.5, cy=0.5), CropPoint(t=(n - 1) * every_s, cx=0.5, cy=0.5)],
                         keyframes=n)
    # Persistent face first (the streamer's webcam), then confidence.
    best = max(tracks, key=lambda t: (len(t), float(np.median([f.score for _, f in t]))))
    xs = np.full(n, np.nan)
    ys = np.full(n, np.nan)
    for k, f in best:
        xs[k], ys[k] = f.cx, f.cy
    # Fill gaps: hold the last position for hold_s, then interpolate.
    known = np.nonzero(~np.isnan(xs))[0]
    idx = np.arange(n)
    xs = np.interp(idx, known, xs[known])
    ys = np.interp(idx, known, ys[known])
    if n >= 3:  # median of 3 kills single-frame outliers
        xs = np.median(np.stack([np.r_[xs[0], xs[:-1]], xs, np.r_[xs[1:], xs[-1]]]), axis=0)
        ys = np.median(np.stack([np.r_[ys[0], ys[:-1]], ys, np.r_[ys[1:], ys[-1]]]), axis=0)
    step = float(cfg.get("max_pan_pct_per_s", 6.0)) / 100.0 * every_s
    xs, ys = _limit_speed(xs, step), _limit_speed(ys, step)
    ts = idx * every_s
    keep = _simplify(ts, xs, ys)

    faces = [f for _, f in best]
    fx = float(np.median([f.x for f in faces]))
    fy = float(np.median([f.y for f in faces]))
    fw = float(np.median([f.w for f in faces]))
    fh = float(np.median([f.h for f in faces]))
    scale = float(cfg.get("facecam_scale", 3.2))
    cw, ch = min(1.0, fw * scale), min(1.0, fh * scale)
    cx, cy = fx + fw / 2, fy + fh / 2
    facecam = RelRect(x=float(np.clip(cx - cw / 2, 0, 1 - cw)), y=float(np.clip(cy - ch / 2, 0, 1 - ch)), w=cw, h=ch)
    return CropTrack(
        source="face",
        confidence=round(float(np.median([f.score for f in faces])), 2),
        face=RelRect(x=fx, y=fy, w=fw, h=fh),
        facecam=facecam,
        points=[CropPoint(t=round(float(ts[i]), 2), cx=round(float(xs[i]), 4), cy=round(float(ys[i]), 4)) for i in keep],
        keyframes=n,
        frames_with_face=len(best),
    )


def detect_track(video: Path, start: float, end: float, src_w: int, src_h: int, detector: FaceDetector,
                 cfg: dict[str, Any], cancel: threading.Event) -> CropTrack:
    every = float(cfg.get("sample_every_s", 1.0))
    dets = [detector.detect(frame) for _, frame in keyframes(video, start, end, every, src_w, src_h, cancel)]
    return build_track(dets, every, cfg)
