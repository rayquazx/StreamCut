"""YAMNet sound-event detector (ONNX, ~15 MB) with a numpy log-mel frontend.

The ONNX model (Qualcomm AI Hub export) takes one log-mel patch [1, 1, 96, 64]
= 0.96 s of 16 kHz audio and returns 521 AudioSet class scores. The frontend
mirrors the original TF YAMNet features: 25 ms periodic Hann window, 10 ms hop,
512-point FFT magnitude, 64 HTK-mel bands 125-7500 Hz, log(mel + 0.001).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
WIN = 400
HOP = 160
NFFT = 512
MEL_BANDS = 64
PATCH_FRAMES = 96
FRAMES_PER_SECOND = SAMPLE_RATE // HOP  # 100


def _hz_to_mel(f: np.ndarray) -> np.ndarray:
    return 1127.0 * np.log1p(f / 700.0)


def mel_matrix() -> np.ndarray:
    """[257, 64] weights, same construction as tf.signal.linear_to_mel_weight_matrix."""
    n_bins = NFFT // 2 + 1
    bin_mel = _hz_to_mel(np.linspace(0.0, SAMPLE_RATE / 2, n_bins))[1:]  # DC bin unused
    edges = np.linspace(_hz_to_mel(np.array(125.0)), _hz_to_mel(np.array(7500.0)), MEL_BANDS + 2)
    lower, center, upper = edges[:-2], edges[1:-1], edges[2:]
    lower_slope = (bin_mel[:, None] - lower) / (center - lower)
    upper_slope = (upper - bin_mel[:, None]) / (upper - center)
    weights = np.maximum(0.0, np.minimum(lower_slope, upper_slope))
    return np.pad(weights, [[1, 0], [0, 0]]).astype(np.float32)


_MEL = mel_matrix()
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WIN) / WIN)).astype(np.float32)  # periodic Hann


def log_mel(samples: np.ndarray) -> np.ndarray:
    """float32 mono 16 kHz in [-1, 1] -> [frames, 64] log-mel (100 frames per second)."""
    if len(samples) < WIN:
        samples = np.pad(samples, (0, WIN - len(samples)))
    n_frames = 1 + (len(samples) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = samples[idx] * _WINDOW
    spec = np.abs(np.fft.rfft(frames, n=NFFT)).astype(np.float32)
    return np.log(spec @ _MEL + 0.001)


class YamNet:
    def __init__(self, model_path: Path, labels_path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.labels = [line.strip() for line in labels_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def class_indices(self, names: list[str]) -> list[int]:
        missing = [n for n in names if n not in self.labels]
        if missing:
            raise ValueError(f"unknown YAMNet classes: {missing}")
        return [self.labels.index(n) for n in names]

    def scores_per_second(self, samples: np.ndarray) -> np.ndarray:
        """One 0.96 s patch per second of audio -> [seconds, 521] scores."""
        mel = log_mel(samples)
        seconds = max(1, int(np.ceil(len(samples) / SAMPLE_RATE)))
        out = np.zeros((seconds, len(self.labels)), dtype=np.float32)
        for s in range(seconds):
            patch = mel[s * FRAMES_PER_SECOND : s * FRAMES_PER_SECOND + PATCH_FRAMES]
            if len(patch) < PATCH_FRAMES:
                patch = np.pad(patch, [[0, PATCH_FRAMES - len(patch)], [0, 0]], constant_values=np.log(0.001))
            out[s] = self.session.run(None, {self.input_name: patch[None, None, :, :]})[0][0]
        return out
