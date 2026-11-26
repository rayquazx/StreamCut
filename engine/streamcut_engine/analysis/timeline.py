"""Unified time scale: second -> features, stored column-wise."""

from __future__ import annotations

from typing import Any

import numpy as np


def build_timeline(n_seconds: int, *parts: dict[str, list[float]]) -> dict[str, Any]:
    columns: dict[str, list[float]] = {}
    for part in parts:
        for name, values in part.items():
            arr = np.zeros(n_seconds, dtype=np.float64)
            src = np.asarray(values, dtype=np.float64)[:n_seconds]
            arr[: len(src)] = src
            columns[name] = [round(float(v), 4) for v in arr]
    return {"seconds": n_seconds, "columns": columns}


def as_arrays(timeline: dict[str, Any]) -> dict[str, np.ndarray]:
    return {k: np.asarray(v, dtype=np.float32) for k, v in timeline["columns"].items()}
