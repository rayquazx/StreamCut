"""Detection quality against the editor's labels (labels.json from «Экспорт разметки»).

A prediction matches a label when their time ranges overlap with IoU >= 0.3 (one-to-one, best overlaps first).
Only the reviewed part of the VOD counts (labels.json -> reviewed_until), so an unwatched hour does not turn
good predictions into false positives.

Per category: TP = matched with the same category; FP = predicted as this category but unmatched or labeled
otherwise; FN = labeled as this category but missed or predicted otherwise. "Detection" ignores categories.
The confusion matrix is label -> prediction ("none" = nothing labeled there, "missed" = nothing predicted).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ..analysis.cache import StepStore
from ..analysis.config import CATEGORIES, load_emotes, load_yaml
from ..detect.llm_detector import run_classify
from ..detect.moments import compute_moments
from ..detect.scoring import merge_weights
from ..projects import ProjectStore

IOU_MIN = 0.3
MODES = ("auto", "rules", "ai")


def iou(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    return inter / union if union > 0 else 0.0


def load_labels(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "labels" not in data or "project_id" not in data:
        raise ValueError(f"{path}: not a labels.json (export it from the Moments screen)")
    return data


def predict(labels_path: Path, mode: str = "auto", client: Any = None) -> list[dict[str, Any]]:
    """Moments for the labeled project from its cached analysis; nothing is written.

    auto  = what the app shows (cached AI verdicts if there are any, else rules)
    rules = rules only
    ai    = classify now with `client` (cached verdicts in classify.json are reused, new ones are not saved)
    """
    folder = Path(labels_path).resolve().parent
    data = load_labels(labels_path)
    p = ProjectStore(folder.parent).load(data["project_id"])
    cache = StepStore(folder)
    if mode in ("auto", "rules"):
        return compute_moments(p, cache, mode)["moments"]
    if mode != "ai":
        raise ValueError(f"unknown mode {mode!r}, expected one of {MODES}")
    if client is None:
        raise ValueError("mode 'ai' needs a running local model (Ollama) — see Settings → AI")
    store = ProjectStore(folder.parent)
    chat_path = store.resolve(p, p.paths.chat)
    raw_chat = json.loads(chat_path.read_text(encoding="utf-8")) if chat_path and chat_path.is_file() else None
    previous = cache.load("classify") if cache.path("classify").is_file() else None
    scfg = merge_weights(load_yaml("scoring.yaml"), p.scoring_overrides)
    classified = run_classify(
        cache.load("timeline"), cache.load("transcribe"), raw_chat, bool(cache.load("chat").get("has_chat")), scfg,
        load_yaml("candidates.yaml"), load_emotes(), client, [], previous, threading.Event(),
    )
    return compute_moments(p, cache, "given", classified)["moments"]


def _empty() -> dict[str, int]:
    return {"tp": 0, "fp": 0, "fn": 0}


def match(pred: list[dict[str, Any]], gold: list[dict[str, Any]], iou_min: float = IOU_MIN
          ) -> list[tuple[int, int]]:
    pairs = sorted(
        ((iou(p["start"], p["end"], g["start"], g["end"]), i, j)
         for i, p in enumerate(pred) for j, g in enumerate(gold)),
        reverse=True,
    )
    used_p: set[int] = set()
    used_g: set[int] = set()
    out = []
    for score, i, j in pairs:
        if score < iou_min:
            break
        if i not in used_p and j not in used_g:
            used_p.add(i)
            used_g.add(j)
            out.append((i, j))
    return out


def evaluate_one(pred: list[dict[str, Any]], labels: dict[str, Any], iou_min: float = IOU_MIN) -> dict[str, Any]:
    until = float(labels.get("reviewed_until") or float("inf"))
    pred = [m for m in pred if m["start"] < until]
    gold = [g for g in labels["labels"] if g["start"] < until]
    pairs = match(pred, gold, iou_min)
    cats = {c: _empty() for c in CATEGORIES}
    det = _empty()
    confusion: dict[str, dict[str, int]] = {}
    errors: list[dict[str, Any]] = []

    def bump(label: str, predicted: str) -> None:
        confusion.setdefault(label, {}).setdefault(predicted, 0)
        confusion[label][predicted] += 1

    matched_p = {i for i, _ in pairs}
    matched_g = {j for _, j in pairs}
    for i, j in pairs:
        pc, gc = pred[i]["category"], gold[j]["category"]
        det["tp"] += 1
        bump(gc, pc)
        if pc == gc:
            cats[gc]["tp"] += 1
        else:
            cats[pc]["fp"] += 1
            cats[gc]["fn"] += 1
            errors.append({"type": "wrong_category", "label": gc, "predicted": pc,
                           "start": gold[j]["start"], "end": gold[j]["end"], "title": gold[j].get("title", "")})
    for i, m in enumerate(pred):
        if i not in matched_p:
            det["fp"] += 1
            cats[m["category"]]["fp"] += 1
            bump("none", m["category"])
            errors.append({"type": "false_positive", "predicted": m["category"], "start": m["start"],
                           "end": m["end"], "title": m.get("title", "")})
    for j, g in enumerate(gold):
        if j not in matched_g:
            det["fn"] += 1
            cats[g["category"]]["fn"] += 1
            bump(g["category"], "missed")
            errors.append({"type": "missed", "label": g["category"], "start": g["start"], "end": g["end"],
                           "title": g.get("title", "")})
    return {"project_id": labels["project_id"], "title": labels.get("title"), "reviewed_until": until,
            "predicted": len(pred), "labeled": len(gold), "categories": cats, "detection": det,
            "confusion": confusion, "errors": errors}


def _prf(c: dict[str, int]) -> dict[str, Any]:
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None
    f1 = 2 * p * r / (p + r) if p is not None and r is not None and p + r else (0.0 if p is not None and r is not None else None)
    return {**c, "precision": p, "recall": r, "f1": f1}


def summarize(results: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    cats = {c: _empty() for c in CATEGORIES}
    det = _empty()
    confusion: dict[str, dict[str, int]] = {}
    for r in results:
        for c, v in r["categories"].items():
            for k in v:
                cats[c][k] += v[k]
        for k in det:
            det[k] += r["detection"][k]
        for g, row in r["confusion"].items():
            for pc, n in row.items():
                confusion.setdefault(g, {}).setdefault(pc, 0)
                confusion[g][pc] += n
    funny_mistakes = sum(confusion.get(c, {}).get("funny", 0) for c in ("sad", "rage"))
    return {"mode": mode, "vods": len(results), "categories": {c: _prf(v) for c, v in cats.items()},
            "detection": _prf(det), "confusion": confusion, "sad_or_rage_as_funny": funny_mistakes,
            "per_vod": results}


def format_report(report: dict[str, Any]) -> str:
    def pct(v: float | None) -> str:
        return "   —" if v is None else f"{v * 100:4.0f}"

    lines = [f"mode={report['mode']}  VODs={report['vods']}", "",
             f"{'category':<12}{'P%':>5}{'R%':>6}{'F1%':>6}{'TP':>6}{'FP':>5}{'FN':>5}"]
    rows = list(report["categories"].items()) + [("detection", report["detection"])]
    for name, v in rows:
        lines.append(f"{name:<12}{pct(v['precision']):>5}{pct(v['recall']):>6}{pct(v['f1']):>6}"
                     f"{v['tp']:>6}{v['fp']:>5}{v['fn']:>5}")
    lines += ["", "confusion (label -> predicted):"]
    for g, row in sorted(report["confusion"].items()):
        cells = ", ".join(f"{pc} {n}" for pc, n in sorted(row.items(), key=lambda x: -x[1]))
        lines.append(f"  {g:<10} {cells}")
    lines += ["", f"sad/rage labeled, predicted funny: {report['sad_or_rage_as_funny']}"]
    return "\n".join(lines)
