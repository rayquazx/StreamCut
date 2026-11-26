"""Per-step result cache: <project>/analysis/<step>.json with a fingerprint.

A step is skipped when its stored fingerprint matches the current one
(step version + relevant config + input file signatures + model).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .config import stable_hash

ANALYSIS_DIR = "analysis"


def file_sig(path: Path | None) -> list[int] | None:
    if path is None or not path.is_file():
        return None
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def fingerprint(**parts: Any) -> str:
    return stable_hash(parts)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


class StepStore:
    def __init__(self, project_dir: Path) -> None:
        self.dir = project_dir / ANALYSIS_DIR

    def path(self, step: str) -> Path:
        return self.dir / f"{step}.json"

    def fingerprint_of(self, step: str) -> str | None:
        path = self.path(step)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("_meta", {}).get("fingerprint")
        except (OSError, ValueError):
            return None

    def is_done(self, step: str, fp: str) -> bool:
        return self.fingerprint_of(step) == fp

    def load(self, step: str) -> dict[str, Any]:
        return json.loads(self.path(step).read_text(encoding="utf-8"))

    def save(self, step: str, fp: str, data: dict[str, Any]) -> Path:
        path = self.path(step)
        write_json_atomic(path, {"_meta": {"fingerprint": fp, "step": step}, **data})
        return path
