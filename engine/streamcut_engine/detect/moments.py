"""Moments: scoring step output + user edits (selection, votes, manual bounds, category).

Detected moments live in analysis/scoring.json (recomputable). User edits live
in project.json (moment_edits, by moment id) and survive re-scoring: when ids
change, an edit moves to the new moment that overlaps its old one the most.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from collections.abc import Callable
from typing import Any, TypeVar

from ..cache import project_cache
from ..errors import EngineError
from ..media import ffmpeg
from ..projects import ProjectStore
from ..schemas import Moment, MomentEdit, MomentPatch, MomentReason, MomentsResponse, Project
from ..tasks import run_in_thread
from ..analysis.cache import StepStore, file_sig, fingerprint
from ..analysis.config import load_yaml, stable_hash
from .base import get_detector
from .llm_detector import annotate_rules, build_llm_moments
from .scoring import Draft, merge_weights, overlap

log = logging.getLogger(__name__)

SCORING_VERSION = 2
MIGRATE_MIN_OVERLAP = 0.5
THUMB_DIR = "thumbs"


E = TypeVar("E")


def moment_id(d: Draft) -> str:
    return f"{d.category}-{int(d.peak)}"


def scoring_fingerprint(p: Project, cache: StepStore) -> str:
    return fingerprint(
        v=SCORING_VERSION,
        cfg=stable_hash(load_yaml("scoring.yaml")),
        overrides=p.scoring_overrides,
        timeline=file_sig(cache.path("timeline")),
        transcript=file_sig(cache.path("transcribe")),
        chat=file_sig(cache.path("chat")),
        classify=file_sig(cache.path("classify")),
        cand=stable_hash(load_yaml("candidates.yaml")),
    )


def run_scoring(p: Project, cache: StepStore) -> dict[str, Any]:
    """Blocking: build moments from cached analysis and save analysis/scoring.json."""
    for step in ("timeline", "transcribe", "chat"):
        if not cache.path(step).is_file():
            raise EngineError("analysis_not_ready", "Run the analysis first", 409)
    cfg = merge_weights(load_yaml("scoring.yaml"), p.scoring_overrides)
    has_chat = bool(cache.load("chat").get("has_chat"))
    timeline, transcript = cache.load("timeline"), cache.load("transcribe")
    sanity_cfg = load_yaml("candidates.yaml").get("sanity")
    classified = cache.load("classify") if cache.path("classify").is_file() else None
    if classified and classified.get("candidates"):  # the AI looked at the candidates
        drafts = build_llm_moments(timeline, transcript, has_chat, cfg, classified, sanity_cfg)
    else:
        drafts = get_detector(cfg.get("detector")).build(timeline, transcript, has_chat, cfg)
        drafts = annotate_rules(drafts, timeline, cfg, sanity_cfg)
    data = {
        "has_chat": has_chat,
        "classifier": (classified or {}).get("model"),
        "moments": [
            {"id": moment_id(d), "category": d.category, "secondary": d.secondary, "peak": d.peak,
             "start": d.start, "end": d.end, "score": d.score, "scores": d.scores, "reasons": d.reasons,
             "tags": d.tags, "title": d.title, "hook": d.hook, "confidence": d.confidence,
             "needs_review": d.needs_review, "flags": d.flags, "source": d.source, "reasoning": d.reasoning,
             "virality": d.virality}
            for d in drafts
        ],
    }
    cache.save("scoring", scoring_fingerprint(p, cache), data)
    return data


def migrate_edits(old: list[dict[str, Any]], new: list[dict[str, Any]], edits: dict[str, E]) -> dict[str, E]:
    """Carry per-moment user data over to the re-scored moment with the largest overlap."""
    new_ids = {m["id"] for m in new}
    by_id_old = {m["id"]: m for m in old}
    result = {mid: e for mid, e in edits.items() if mid in new_ids}
    for mid, edit in edits.items():
        if mid in new_ids or mid not in by_id_old:
            continue
        o = by_id_old[mid]
        best = max(
            (m for m in new if m["id"] not in result),
            key=lambda m: overlap(o["start"], o["end"], m["start"], m["end"]),
            default=None,
        )
        if best is not None and overlap(o["start"], o["end"], best["start"], best["end"]) >= MIGRATE_MIN_OVERLAP:
            result[best["id"]] = edit
    return result


class MomentService:
    def __init__(self, store: ProjectStore, thumb_concurrency: int = 3) -> None:
        self.store = store
        self._thumb_sem: asyncio.Semaphore | None = None
        self._thumb_concurrency = thumb_concurrency
        self._lock = threading.Lock()
        # The editor's corrections -> streamer profile (few-shot examples): (project, moment, kind, label)
        self.on_feedback: Callable[[Project, dict[str, Any], str, str | None], None] | None = None

    # --- reading -------------------------------------------------------------
    def _raw(self, p: Project) -> dict[str, Any] | None:
        cache = StepStore(Path(p.dir))
        if not cache.path("scoring").is_file():
            return None
        return cache.load("scoring")

    @staticmethod
    def _merge(m: dict[str, Any], edit: MomentEdit | None) -> Moment:
        start = edit.start if edit and edit.start is not None else m["start"]
        end = edit.end if edit and edit.end is not None else m["end"]
        return Moment(
            id=m["id"], start=start, end=end, peak=m["peak"], auto_start=m["start"], auto_end=m["end"],
            score=m["score"], category=(edit.category if edit and edit.category else m["category"]),
            auto_category=m["category"], secondary=m.get("secondary"), scores=m["scores"],
            reasons=[MomentReason(**r) for r in m["reasons"]], tags=m["tags"], title=m["title"],
            hook=m.get("hook", False), selected=bool(edit and edit.selected), vote=edit.vote if edit else 0,
            edited=bool(edit and (edit.start is not None or edit.end is not None)),
            confidence=m.get("confidence", 0.0), needs_review=m.get("needs_review", False),
            flags=m.get("flags", []), source=m.get("source", "rules"), reasoning=m.get("reasoning"),
            virality=m.get("virality"),
        )

    def list(self, project_id: str) -> MomentsResponse:
        p = self.store.load(project_id)
        raw = self._raw(p)
        if raw is None:
            return MomentsResponse(project_id=p.id, ready=False, moments=[])
        moments = [self._merge(m, p.moment_edits.get(m["id"])) for m in raw["moments"]]
        return MomentsResponse(project_id=p.id, ready=True, has_chat=raw.get("has_chat", False),
                               classifier=raw.get("classifier"), moments=moments)

    # --- edits ---------------------------------------------------------------
    def patch(self, project_id: str, moment_id_: str, body: MomentPatch) -> Moment:
        with self._lock:  # read-modify-write of project.json
            p = self.store.load(project_id)
            raw = self._raw(p)
            m = next((x for x in (raw or {}).get("moments", []) if x["id"] == moment_id_), None)
            if m is None:
                raise EngineError("moment_not_found", f"Moment {moment_id_} not found", 404)
            edit = p.moment_edits.get(moment_id_, MomentEdit()).model_copy()
            if body.selected is not None:
                edit.selected = body.selected
            if body.vote is not None:
                edit.vote = body.vote
            if body.category is not None:  # choosing the detected category again clears the override
                edit.category = None if body.category.value == m["category"] else body.category
            if body.reset_bounds:
                edit.start = edit.end = None
            if body.start is not None or body.end is not None:
                start = body.start if body.start is not None else (edit.start if edit.start is not None else m["start"])
                end = body.end if body.end is not None else (edit.end if edit.end is not None else m["end"])
                duration = p.metadata.duration_s or float("inf")
                if not (0 <= start < end <= duration + 0.5) or end - start < 1.0:
                    raise EngineError("invalid_bounds", "Start must be before end (min 1 s, inside the video)", 400)
                edit.start, edit.end = round(start, 2), round(end, 2)
            p.moment_edits[moment_id_] = edit
            self.store.save(p)
            self._feedback(p, m, body, edit)
            return self._merge(m, edit)

    def _feedback(self, p: Project, m: dict[str, Any], body: MomentPatch, edit: MomentEdit) -> None:
        if self.on_feedback is None:
            return
        if body.category is None and body.vote is None:
            return
        # One current verdict per moment from the whole edit: a relabel beats a vote; nothing left = clear.
        if edit.category:
            kind, label = "relabel", edit.category.value
        else:
            kind, label = {1: ("confirm", None), -1: ("reject", None)}.get(edit.vote, ("clear", None))
        try:
            self.on_feedback(p, m, kind, label)
        except Exception:  # the edit itself is saved; losing one example must not fail it
            log.warning("feedback for %s/%s not recorded", p.id, m["id"], exc_info=True)

    # --- rescoring -----------------------------------------------------------
    def rescore_sync(self, project_id: str, weights: dict[str, dict[str, float]] | None, reset: bool) -> MomentsResponse:
        with self._lock:
            p = self.store.load(project_id)
            if reset:
                p.scoring_overrides = {}
            elif weights is not None:
                cats = load_yaml("scoring.yaml").get("categories", {})
                unknown = [c for c in weights if c not in cats]
                if unknown:
                    raise EngineError("invalid_weights", f"Unknown categories: {unknown}", 400)
                for cat, w in weights.items():
                    p.scoring_overrides.setdefault(cat, {}).update(w)
            old = (self._raw(p) or {}).get("moments", [])
            data = run_scoring(p, StepStore(Path(p.dir)))
            p.moment_edits = migrate_edits(old, data["moments"], p.moment_edits)
            p.clip_compositions = migrate_edits(old, data["moments"], p.clip_compositions)
            p.clip_edits = migrate_edits(old, data["moments"], p.clip_edits)
            self.store.save(p)
        return self.list(project_id)

    def after_pipeline_scoring(self, project_id: str, old: list[dict[str, Any]]) -> None:
        with self._lock:
            p = self.store.load(project_id)
            new = (self._raw(p) or {}).get("moments", [])
            p.moment_edits = migrate_edits(old, new, p.moment_edits)
            p.clip_compositions = migrate_edits(old, new, p.clip_compositions)
            p.clip_edits = migrate_edits(old, new, p.clip_edits)
            self.store.save(p)

    # --- thumbnails ----------------------------------------------------------
    async def thumbnail(self, project_id: str, moment_id_: str) -> Path:
        p = self.store.load(project_id)
        raw = self._raw(p)
        m = next((x for x in (raw or {}).get("moments", []) if x["id"] == moment_id_), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {moment_id_} not found", 404)
        dst = project_cache(p, THUMB_DIR) / f"{moment_id_}.jpg"
        if dst.is_file():
            return dst
        video = self.store.resolve(p, p.paths.video)
        if video is None or not video.is_file():
            raise EngineError("file_not_found", "Source video is missing", 404, params={"path": str(video)})
        if self._thumb_sem is None:
            self._thumb_sem = asyncio.Semaphore(self._thumb_concurrency)
        async with self._thumb_sem:
            if not dst.is_file():
                at = float(m["peak"])
                await run_in_thread(lambda c: ffmpeg.make_frame(video, dst, at, 360, c))
        return dst


def read_scoring(cache: StepStore) -> list[dict[str, Any]]:
    try:
        return json.loads(cache.path("scoring").read_text(encoding="utf-8")).get("moments", [])
    except (OSError, ValueError):
        return []
