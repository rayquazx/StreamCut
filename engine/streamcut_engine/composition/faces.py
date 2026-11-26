"""Face detection (YuNet ONNX, ~230 KB) and a smoothed crop trajectory.

YuNet takes a 640x640 BGR image (0..255, NCHW) and returns per-anchor class,
objectness, box and 5 landmarks for strides 8/16/32. Decoding follows OpenCV's
FaceDetectorYN: score = sqrt(cls * obj), centre = (cell + offset) * stride,
size = exp(log_size) * stride. Frames are letterboxed into 640x640.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

INPUT = 640
STRIDES = (8, 16, 32)


@dataclass(frozen=True)
class Face:
    """Box in relative frame coordinates (0..1) + detector confidence."""

    x: float
    y: float
    w: float
    h: float
    score: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class FaceDetector(Protocol):
    def detect(self, rgb: np.ndarray) -> list[Face]:
        """rgb: HxWx3 uint8 -> faces sorted by score (best first)."""
        ...


def _nms(boxes: np.ndarray, scores: np.ndarray, iou: float) -> list[int]:
    order = np.argsort(scores)[::-1]
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        ratio = inter / (area[i] + area[order[1:]] - inter + 1e-9)
        order = order[1:][ratio < iou]
    return keep


class YuNet:
    def __init__(self, model_path: Path, score_threshold: float = 0.6, nms_iou: float = 0.3) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.output_names = [o.name for o in self.session.get_outputs()]
        self.score_threshold = score_threshold
        self.nms_iou = nms_iou

    def detect(self, rgb: np.ndarray) -> list[Face]:
        h, w = rgb.shape[:2]
        scale = INPUT / max(h, w)
        nh, nw = int(round(h * scale)), int(round(w * scale))
        # nearest-neighbour resize in numpy (keeps dependencies at zero)
        ys = (np.arange(nh) / scale).astype(int).clip(0, h - 1)
        xs = (np.arange(nw) / scale).astype(int).clip(0, w - 1)
        canvas = np.zeros((INPUT, INPUT, 3), dtype=np.float32)
        canvas[:nh, :nw] = rgb[ys][:, xs][:, :, ::-1]  # RGB -> BGR
        blob = canvas.transpose(2, 0, 1)[None]
        out = dict(zip(self.output_names, self.session.run(None, {self.input_name: blob})))

        boxes, scores = [], []
        for s in STRIDES:
            cols = INPUT // s
            cls = np.clip(out[f"cls_{s}"][0, :, 0], 0, 1)
            obj = np.clip(out[f"obj_{s}"][0, :, 0], 0, 1)
            score = np.sqrt(cls * obj)
            idx = np.nonzero(score >= self.score_threshold)[0]
            if not idx.size:
                continue
            bb = out[f"bbox_{s}"][0, idx]
            r, c = idx // cols, idx % cols
            cx, cy = (c + bb[:, 0]) * s, (r + bb[:, 1]) * s
            bw, bh = np.exp(bb[:, 2]) * s, np.exp(bb[:, 3]) * s
            boxes.append(np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], axis=1))
            scores.append(score[idx])
        if not boxes:
            return []
        all_boxes = np.concatenate(boxes) / scale  # back to source pixels
        all_scores = np.concatenate(scores)
        faces = []
        for i in _nms(all_boxes, all_scores, self.nms_iou):
            x1, y1, x2, y2 = all_boxes[i]
            x1, y1 = max(x1, 0.0), max(y1, 0.0)
            x2, y2 = min(x2, w), min(y2, h)
            if x2 <= x1 or y2 <= y1:
                continue
            faces.append(Face(x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h, round(float(all_scores[i]), 3)))
        return sorted(faces, key=lambda f: f.score, reverse=True)
