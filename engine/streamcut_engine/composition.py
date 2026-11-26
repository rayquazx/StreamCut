"""Local, resolution-independent composition previews."""
import base64
import json
from functools import lru_cache
from pathlib import Path

import av
import cv2
import numpy as np

from .errors import EngineError
from .schemas.composition import CompositionPreview, Face, Rect


@lru_cache(maxsize=8)
def read_frame(path: Path, mtime: int, time: float):
    try:
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            origin = stream.start_time or 0
            if time and stream.duration:
                time = min(time, max(0, float(stream.duration * stream.time_base) - 0.1))
            if time:
                container.seek(origin + int(time / stream.time_base), stream=stream, backward=True)
            frame = None
            for frame in container.decode(stream):
                if frame.pts is None or float((frame.pts - origin) * stream.time_base) >= time - 0.05:
                    break
            if frame is None:
                raise ValueError("Frame unavailable")
            scale = min(1, 960 / max(frame.width, frame.height))
            return frame.reformat(max(1, round(frame.width * scale)), max(1, round(frame.height * scale)),
                                  format="rgb24").to_ndarray()
    except (OSError, ValueError, IndexError, av.FFmpegError) as exc:
        raise EngineError("file_unreadable", "Cannot decode preview frame", 422) from exc


def resize(image, width, height):
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(image), format="rgb24")
    return frame.reformat(width, height, format="rgb24").to_ndarray()


def draw(canvas, image, slot, face=None, fit=False, closeup=False):
    x, y, w, h = slot
    ih, iw = image.shape[:2]
    cx, cy = iw / 2, ih / 2
    if face:
        fx, fy, fw, fh, score = face
        cx, cy = fx + fw / 2, fy + fh / 2
    if fit:
        scale = min(w / iw, h / ih)
        dw, dh = max(1, round(iw * scale)), max(1, round(ih * scale))
        x, y = x + (w - dw) // 2, y + (h - dh) // 2
        left = top = 0
        cw, ch = iw, ih
    else:
        scale = min(iw / w, ih / h)
        if face and closeup:
            scale = min(scale, max(fw * 2 / w, fh * 2 / h))
        cw, ch = max(1, round(w * scale)), max(1, round(h * scale))
        left = int(np.clip(cx - cw / 2, 0, iw - cw))
        top = int(np.clip(cy - ch / 2, 0, ih - ch))
        dw, dh = w, h
    canvas[y:y+dh, x:x+dw] = resize(image[top:top+ch, left:left+cw], dw, dh)
    crop = Rect(x=left*100/iw, y=top*100/ih, width=cw*100/iw, height=ch*100/ih)
    box = None
    if face:
        l, r = np.clip([(fx-left)/cw, (fx+fw-left)/cw], 0, 1)
        t, b = np.clip([(fy-top)/ch, (fy+fh-top)/ch], 0, 1)
        height, width = canvas.shape[:2]
        box = Face(x=(x+l*dw)*100/width, y=(y+t*dh)*100/height,
                    width=(r-l)*dw*100/width, height=(b-t)*dh*100/height, confidence=score)
    return crop, box


def detect_face(image):
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes, _, weights = detector.detectMultiScale3(cv2.cvtColor(image, cv2.COLOR_RGB2GRAY),
                                                   1.12, 5, outputRejectLevels=True)
    if len(boxes):
        i = int(np.argmax(weights))
        return (*map(int, boxes[i]), float(weights[i]))
    return None


@lru_cache(maxsize=12)
def base_frame(path, stamp, time, width, height, layout, ratio, corner, pip_size, second, background):
    image = read_frame(path, stamp, time)
    face = detect_face(image)
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    if background == "plum":
        canvas[:] = (53, 32, 67)
    elif isinstance(background, Path):
        draw(canvas, read_frame(background, background.stat().st_mtime_ns, 0), (0, 0, width, height))
    main_height = round(height * ratio) if layout == "split" else height
    crop, box = draw(canvas, image, (0, 0, width, main_height), face, fit=background != "black")
    second_crop = None
    if layout != "clean":
        inset = image if not second else read_frame(second, second.stat().st_mtime_ns, time)
        inset_face = face if not second else detect_face(inset)
        if layout == "split":
            slot = (0, main_height, width, height - main_height)
        else:
            size = max(1, round(min(width, height) * pip_size))
            margin = max(1, round(min(width, height) * .04))
            slot = (margin if corner[1] == "l" else width-size-margin,
                    margin if corner[0] == "t" else height-size-margin, size, size)
        second_crop, inset_box = draw(canvas, inset, slot, inset_face, closeup=not second)
        box = inset_box or box
    codec = av.CodecContext.create("mjpeg", "w")
    codec.width, codec.height, codec.pix_fmt = width, height, "yuvj420p"
    frame = av.VideoFrame.from_ndarray(canvas, format="rgb24")
    packet = b"".join(bytes(p) for p in codec.encode(frame) + codec.encode(None))
    return "data:image/jpeg;base64," + base64.b64encode(packet).decode("ascii"), box, crop, second_crop


@lru_cache(maxsize=2)
def segments(path, stamp):
    return json.loads(path.read_bytes()).get("segments", [])


def render_preview(project, path, moment, body, asset_file):
    clip, frame = body.clip, body.frame
    time = min(max(moment.start, body.time), max(moment.start, moment.end - 0.05))
    scale = min(1, 720 / max(frame.width, frame.height))
    w, h = [max(2, round(n * scale / 2) * 2) for n in (frame.width, frame.height)]
    background = clip.background if clip.background in ("black", "plum") else asset_file(clip.background)
    image, face, crop, second_crop = base_frame(path, path.stat().st_mtime_ns, time, w, h, clip.layout, clip.ratio, clip.corner,
                             clip.pip_size, asset_file(clip.second_id) if clip.second_id else None, background)
    transcript = Path(project.dir) / "analysis" / "transcribe.json"
    caption = ""
    if transcript.exists():
        caption = next((s["text"].strip() for s in segments(transcript, transcript.stat().st_mtime_ns)
                        if s["s"] <= time < s["e"]), "")
    # Normalized editorial guides for each portrait platform.
    right, bottom = {"tiktok": (18, 20), "reels": (15, 22), "shorts": (17, 17)}[clip.platform]
    zones = [Rect(x=100-right, y=32, width=right, height=68-bottom),
             Rect(x=0, y=100-bottom, width=100, height=bottom)]
    banner = None
    key = clip.banner_id or body.banner_id
    if key and clip.show_banner:
        asset = json.loads(asset_file(key).with_suffix(".json").read_bytes())
        aspect = asset["height"] * frame.width / (asset["width"] * frame.height)
        bw = min(28, 30 / aspect)
        banner = Rect(**clip.banner.model_dump(), width=bw, height=bw*aspect)
    warning = bool(banner and any(banner.x < z.x+z.width and banner.x+banner.width > z.x
                                  and banner.y < z.y+z.height and banner.y+banner.height > z.y for z in zones))
    return CompositionPreview(image=image, face=face, source_crop=crop, second_crop=second_crop,
                              subtitle=Rect(**clip.subtitle.model_dump(), width=70, height=10),
                              caption=caption, zones=zones, banner=banner, warning=warning)
