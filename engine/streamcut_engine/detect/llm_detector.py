"""Context classification of candidate moments by an LLM (Phase 2).

classify step (pipeline):  candidates -> one JSON verdict per candidate -> analysis/classify.json
scoring step:              classify.json -> moments (sanity checks, snapped bounds, reasons)

The classify file keeps the candidates themselves, so re-scoring with new weights never calls the model.
Verdicts are cached per candidate (package + provider + model + prompt version + few-shot): a resumed
or repeated analysis classifies only what is new. A candidate without a verdict (the model failed or is
gone) falls back to the rules, so the analysis always finishes.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from ..analysis.config import stable_hash
from ..errors import EngineError
from ..llm import JsonClient
from . import sanity
from .candidates import Candidate, Sentences, build_candidates, snap_clip
from .prompt import OUT_CATEGORIES, PROMPT_VERSION, SCHEMA, SYSTEM, TITLE_MAX_CHARS, user_message
from .scoring import (Draft, Speech, _fit, category_weights, compute_signals, make_reasons, make_title, overlap,
                      score_window)

log = logging.getLogger(__name__)

CLASSIFY_VERSION = 1
_FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")  # CJK / kana / hangul
MAX_CONSECUTIVE_FAILURES = 3  # the model is down: stop asking, the rest goes to the rules


def verdict_key(package: dict[str, Any], client: JsonClient, examples: list[dict[str, Any]],
                language: str | None = None) -> str:
    return stable_hash([package, client.name, client.model, PROMPT_VERSION, examples, language])


def _readable(text: str, language: str | None) -> str:
    """Drop text in a script the editor cannot read (small models drift into Chinese)."""
    return "" if language in ("ru", "en") and _FOREIGN.search(text) else text


_HASHTAG = re.compile(r"#\w*")
_EMOJI_CHAR = "[\U0001F000-\U0001FAFF\u2600-\u27bf\u2b00-\u2bff]"
# One emoji with its skin tone / variation selector and ZWJ-joined parts (a man shrugging is one emoji)
_EMOJI = re.compile(f"{_EMOJI_CHAR}[\ufe0f\U0001F3FB-\U0001F3FF]?(?:\u200d{_EMOJI_CHAR}\ufe0f?)*")
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")


def clean_title(text: str, language: str | None) -> str:
    """Small models stuff titles with hashtags and emoji chains: keep words and at most one emoji."""
    text = _HASHTAG.sub(" ", text)
    seen: list[bool] = []

    def first_only(m: re.Match[str]) -> str:
        seen.append(True)
        return m.group(0) if len(seen) == 1 else ""

    text = _EMPTY_BRACKETS.sub("", _EMOJI.sub(first_only, text))
    text = " ".join(text.split()).strip("\"«» ")
    if len(text) > TITLE_MAX_CHARS:
        text = text[:TITLE_MAX_CHARS + 1].rsplit(" ", 1)[0].rstrip(",.;:—- ")
    return _readable(text, language)


def normalize(raw: dict[str, Any], ctx_len: float, language: str | None = None) -> dict[str, Any]:
    """Validate the model's JSON; raises ValueError when it is unusable."""
    cat = str(raw.get("category", "")).strip().lower()
    if cat not in OUT_CATEGORIES:
        raise ValueError(f"unknown category {cat!r}")
    conf = float(raw.get("confidence", 0.0))
    if conf > 1.0:  # "85" instead of 0.85
        conf = conf / 100.0
    start, end = float(raw.get("start", 0.0)), float(raw.get("end", 0.0))
    return {
        "category": cat,
        "confidence": round(min(max(conf, 0.0), 1.0), 3),
        "reasoning": _readable(" ".join(str(raw.get("reasoning", "")).split())[:400], language),
        "start": min(max(start, 0.0), ctx_len),
        "end": min(max(end, 0.0), ctx_len),
        "hook_title": clean_title(str(raw.get("hook_title", "")), language),
        "virality": int(min(max(float(raw.get("virality_score", 0)), 0), 100)),
    }


def classify(
    candidates: list[Candidate],
    client: JsonClient,
    examples: list[dict[str, Any]],
    cached: dict[str, dict[str, Any]],
    cancel: threading.Event,
    on_progress: Callable[[int, int], None] | None = None,
    on_verdict: Callable[[str, dict[str, Any]], None] | None = None,
    language: str | None = None,
) -> tuple[dict[str, dict[str, Any] | None], int]:
    """-> (candidate id -> verdict or None, failures). `cached` = verdict key -> verdict (reused)."""
    verdicts: dict[str, dict[str, Any] | None] = {}
    failures = consecutive = 0
    for i, cand in enumerate(candidates):
        if cancel.is_set():
            raise InterruptedError("classification cancelled")
        key = verdict_key(cand.package, client, examples, language)
        if key in cached:
            verdicts[cand.id] = cached[key]
        elif consecutive >= MAX_CONSECUTIVE_FAILURES:
            verdicts[cand.id] = None
        else:
            verdict = None
            for attempt in range(2):  # one retry: small models sometimes break the format
                try:
                    raw = client.complete_json(SYSTEM, user_message(cand.package, examples, language), SCHEMA)
                    verdict = normalize(raw, cand.ctx_end - cand.ctx_start, language)
                    break
                except (ValueError, TypeError) as exc:
                    log.info("classify %s: unusable answer (%s), attempt %d", cand.id, exc, attempt + 1)
                except EngineError as exc:
                    log.warning("classify %s: %s %s", cand.id, exc.code, exc.message)
                    if exc.code in ("network", "llm_auth"):
                        break
            verdicts[cand.id] = verdict
            if verdict is None:
                failures += 1
                consecutive += 1
            else:
                consecutive = 0
                cached[key] = verdict
                if on_verdict:
                    on_verdict(key, verdict)
        if on_progress:
            on_progress(i + 1, len(candidates))
    if consecutive >= MAX_CONSECUTIVE_FAILURES:
        log.warning("classifier stopped after %d failures in a row; the rest uses the rules", consecutive)
    return verdicts, failures


def run_classify(
    timeline: dict[str, Any],
    transcript: dict[str, Any],
    chat: dict[str, Any] | None,
    has_chat: bool,
    scoring_cfg: dict[str, Any],
    cand_cfg: dict[str, Any],
    emotes: dict[str, set[str]],
    client: JsonClient | None,
    examples: list[dict[str, Any]],
    previous: dict[str, Any] | None,
    cancel: threading.Event,
    on_progress: Callable[[int, int], None] | None = None,
    save_partial: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Blocking: the classify.json payload. Without a client: no candidates, the rules decide."""
    if client is None:
        return {"v": CLASSIFY_VERSION, "provider": None, "model": None, "candidates": [], "verdicts": {}, "failures": 0}
    candidates = build_candidates(timeline, transcript, chat, has_chat, scoring_cfg, cand_cfg, emotes)
    cached: dict[str, dict[str, Any]] = dict((previous or {}).get("cache") or {})
    payload: dict[str, Any] = {"v": CLASSIFY_VERSION, "provider": client.name, "model": client.model,
                               "candidates": [c.to_json() for c in candidates], "cache": cached}

    def keep(key: str, verdict: dict[str, Any]) -> None:  # resumable: save after every answer
        if save_partial:
            save_partial(payload)

    verdicts, failures = classify(candidates, client, examples, cached, cancel, on_progress, keep,
                                  transcript.get("language"))
    payload.update(verdicts=verdicts, failures=failures)
    return payload


# --- classify.json -> moments ---------------------------------------------------------------


def _candidate(d: dict[str, Any]) -> Candidate:
    return Candidate(**{k: d[k] for k in Candidate.__dataclass_fields__ if k in d})


def build_llm_moments(
    timeline: dict[str, Any],
    transcript: dict[str, Any],
    has_chat: bool,
    cfg: dict[str, Any],
    classify_data: dict[str, Any],
    sanity_cfg: dict[str, Any] | None = None,
) -> list[Draft]:
    cols = {k: np.asarray(v, dtype=np.float32) for k, v in timeline["columns"].items()}
    n = int(timeline["seconds"])
    signals = {k: _fit(v, n) for k, v in compute_signals(cols, cfg).items()}
    weights = category_weights(cfg, has_chat)
    bound = cfg["boundaries"]
    speech = Speech(transcript, float(bound["pause_min_s"]))
    sentences = Sentences(transcript)
    verdicts = classify_data.get("verdicts") or {}
    drafts: list[Draft] = []
    for cd in classify_data.get("candidates") or []:
        cand = _candidate(cd)
        verdict = verdicts.get(cand.id)
        if verdict is not None and verdict["category"] == "none":
            continue
        start, end = cand.start, cand.end
        if verdict is not None and verdict["end"] - verdict["start"] >= 5:
            start, end = snap_clip(cand.ctx_start + verdict["start"], cand.ctx_start + verdict["end"], cand.peak,
                                   sentences, speech, bound, 8.0, float(n))
        a, b = int(start), max(int(np.ceil(end)), int(start) + 1)
        totals, parts = score_window(a, b, signals, weights, cfg.get("gates"))
        scores = {c: int(round(min(100.0, v))) for c, v in totals.items()}
        if verdict is not None:
            category, confidence, source = verdict["category"], verdict["confidence"], "llm"
            evidence = sanity.package_evidence(cand.package)
        else:
            category = max(scores, key=lambda c: scores[c])
            confidence, source = sanity.rules_confidence(scores), "rules"
            evidence = sanity.timeline_evidence(cols, signals, a, b)
        category, confidence, flags, review = sanity.check(category, confidence, evidence, sanity_cfg)
        reasons = make_reasons(parts.get(category, {}), cols, signals, a, b, cfg)
        d = Draft(category=category, peak=cand.peak, start=start, end=end,
                  score=verdict["virality"] if verdict else scores[category], scores=scores, reasons=reasons,
                  tags=[r["signal"] for r in reasons[:4]], confidence=confidence, needs_review=review,
                  flags=flags, source=source)
        if verdict is not None:
            d.reasoning = verdict["reasoning"] or None
            d.virality = verdict["virality"]
            d.title = verdict["hook_title"]
        drafts.append(d)
    drafts.sort(key=lambda d: (d.score, d.confidence), reverse=True)
    kept: list[Draft] = []
    max_overlap = float(cfg.get("dedupe", {}).get("max_overlap", 0.15))
    for d in drafts:
        if all(overlap(d.start, d.end, k.start, k.end) <= max_overlap for k in kept):
            kept.append(d)
    for d in kept:
        if not d.title:
            d.title = make_title(transcript, d.start, d.end, d.peak, int(cfg.get("title", {}).get("max_chars", 60)))
    return kept


def annotate_rules(drafts: list[Draft], timeline: dict[str, Any], cfg: dict[str, Any],
                   sanity_cfg: dict[str, Any] | None = None) -> list[Draft]:
    """Rules path: the same confidence / sanity / review flags as the AI path."""
    cols = {k: np.asarray(v, dtype=np.float32) for k, v in timeline["columns"].items()}
    n = int(timeline["seconds"])
    signals = {k: _fit(v, n) for k, v in compute_signals(cols, cfg).items()}
    for d in drafts:
        a, b = int(d.start), max(int(np.ceil(d.end)), int(d.start) + 1)
        evidence = sanity.timeline_evidence(cols, signals, a, b)
        d.category, d.confidence, d.flags, d.needs_review = sanity.check(
            d.category, sanity.rules_confidence(d.scores), evidence, sanity_cfg)
        d.source = "rules"
    return drafts
