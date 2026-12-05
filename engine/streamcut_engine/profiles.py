"""Streamer profiles: custom emotes, baseline loudness / chat speed, and the editor's corrections.

<data dir>/profiles/<id>/profile.json   — name, custom emotes per category, baseline (moving average over VODs)
<data dir>/profiles/<id>/feedback.jsonl — one line per correction (append-only: a crash never loses older ones)

The id is "<platform>-<channel>" for downloaded VODs; a local file without a channel gets a profile of its
own project ("project-<id>"). Corrections become few-shot examples for the AI classifier: the latest ones
per moment, relabels first (they teach the most).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from .analysis.cache import write_json_atomic
from .analysis.config import CATEGORIES
from .models import data_dir
from .schemas import Project, StreamerProfile, StreamerProfileUpdate

log = logging.getLogger(__name__)

FEW_SHOT_N = 6
MAX_EMOTES = 50          # per category
BASELINE_KEEP = 0.7      # moving average weight of the previous VODs


def profiles_dir() -> Path:
    env = os.environ.get("STREAMCUT_PROFILES_DIR")
    return Path(env) if env else data_dir() / "profiles"


def profile_id(p: Project) -> str:
    channel = (p.metadata.channel or "").strip().lower()
    if channel and p.source.platform:
        slug = re.sub(r"[^\w.-]+", "_", channel, flags=re.UNICODE).strip("._")[:64]
        if slug:
            return f"{p.source.platform.value}-{slug}"
    return f"project-{p.id}"


def _clean_emotes(raw: dict[str, list[str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for cat in CATEGORIES:
        seen: list[str] = []
        for e in raw.get(cat) or []:
            e = str(e).strip()
            if e and len(e) <= 40 and e not in seen:
                seen.append(e)
        if seen:
            out[cat] = seen[:MAX_EMOTES]
    return out


class ProfileStore:
    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return self._root or profiles_dir()

    def _dir(self, pid: str) -> Path:
        return self.root / pid

    # --- profile.json --------------------------------------------------------
    def _read(self, pid: str) -> dict[str, Any]:
        path = self._dir(pid) / "profile.json"
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("profile %s unreadable (%s), starting over", pid, exc)
            return {}

    def _write(self, pid: str, data: dict[str, Any]) -> None:
        folder = self._dir(pid)
        folder.mkdir(parents=True, exist_ok=True)
        write_json_atomic(folder / "profile.json", data)

    def get(self, p: Project) -> StreamerProfile:
        pid = profile_id(p)
        data = self._read(pid)
        return StreamerProfile(
            id=pid, name=data.get("name") or p.metadata.channel or p.name,
            custom_emotes=_clean_emotes(data.get("custom_emotes") or {}),
            baseline_lufs=data.get("baseline_lufs"), baseline_chat_rate=data.get("baseline_chat_rate"),
            vods=int(data.get("vods", 0)), feedback=len(self._feedback(pid)),
        )

    def update(self, p: Project, body: StreamerProfileUpdate) -> StreamerProfile:
        pid = profile_id(p)
        with self._lock:
            data = self._read(pid)
            data.setdefault("name", p.metadata.channel or p.name)
            if body.custom_emotes is not None:
                data["custom_emotes"] = _clean_emotes(body.custom_emotes)
            self._write(pid, data)
        return self.get(p)

    def custom_emotes(self, p: Project) -> dict[str, list[str]]:
        return _clean_emotes(self._read(profile_id(p)).get("custom_emotes") or {})

    def record_baseline(self, p: Project, columns: dict[str, list[float]], analysis_key: str) -> None:
        """Moving average of this streamer's typical loudness and chat speed (one VOD counted once)."""
        pid = profile_id(p)
        with self._lock:
            data = self._read(pid)
            counted = data.setdefault("counted", [])
            if analysis_key in counted:
                return
            for key, col in (("baseline_lufs", "lufs"), ("baseline_chat_rate", "chat_rate")):
                x = np.asarray(columns.get(col) or [], dtype=np.float64)
                x = x[np.isfinite(x)]
                if col == "lufs":
                    x = x[x > -70]  # silence says nothing about how loud the streamer is
                if not x.size:
                    continue
                value = float(np.median(x)) if col == "lufs" else float(np.mean(x))
                old = data.get(key)
                data[key] = round(value if old is None else BASELINE_KEEP * old + (1 - BASELINE_KEEP) * value, 3)
            data.setdefault("name", p.metadata.channel or p.name)
            data["vods"] = int(data.get("vods", 0)) + 1
            data["counted"] = (counted + [analysis_key])[-200:]
            self._write(pid, data)

    # --- feedback.jsonl ------------------------------------------------------
    def _feedback(self, pid: str) -> list[dict[str, Any]]:
        path = self._dir(pid) / "feedback.jsonl"
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                log.warning("profile %s: skipping a broken feedback line", pid)
        return out

    def record_feedback(self, p: Project, moment: dict[str, Any], kind: str, label: str | None) -> None:
        """kind: relabel | reject | confirm | clear (undoes the editor's earlier verdict on this moment)."""
        pid = profile_id(p)
        entry = {
            "t": round(time.time(), 1), "project": p.id, "moment": moment["id"], "kind": kind,
            "detected": moment.get("category"), "label": label, "source": moment.get("source", "rules"),
            "title": moment.get("title", ""), "reasoning": moment.get("reasoning"),
            "evidence": [r["label"] for r in moment.get("reasons", [])[:5]],
        }
        with self._lock:
            folder = self._dir(pid)
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "feedback.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def examples(self, p: Project, n: int = FEW_SHOT_N) -> list[dict[str, Any]]:
        """The latest verdict per moment, relabels first, then rejects, then confirms; at most n."""
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for e in self._feedback(profile_id(p)):
            latest[(e.get("project", ""), e.get("moment", ""))] = e
        live = sorted((e for e in latest.values() if e.get("kind") != "clear"), key=lambda e: -e.get("t", 0))
        order = {"relabel": 0, "reject": 1, "confirm": 2}
        live.sort(key=lambda e: order.get(e.get("kind", ""), 3))  # stable: newest first within a kind
        out = []
        for e in live[:n]:
            verdict = {"relabel": e.get("label"), "reject": "none", "confirm": e.get("detected")}.get(e["kind"])
            out.append({"evidence": e.get("evidence", []), "quote": e.get("title", ""),
                        "detected": e.get("detected"), "editor_says": verdict})
        return out
