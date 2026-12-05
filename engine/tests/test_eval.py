"""Labeling (missed moments, labels.json) and the evaluation script, with a synthetic quality floor."""

import json
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from streamcut_engine.analysis.cache import StepStore
from streamcut_engine.eval import evaluate_one, iou, predict, summarize
from streamcut_engine.eval.__main__ import main as eval_main
from streamcut_engine.main import create_app
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import ProjectMetadata, ProjectSource, ProjectStatus, SourceKind

from .conftest import TOKEN
from .test_llm_detector import FakeAI
from .test_scoring import FUNNY_T, N, RAGE_T, SAD_T, synthetic_timeline, synthetic_transcript

DEATH_T = 200  # the streamer dies, chat spams F: must not come out funny


def lab(cat, start, end, kind="confirmed"):
    return {"id": f"{cat}-{start}", "category": cat, "start": start, "end": end, "kind": kind}


def test_iou_and_metrics_with_confusion_and_reviewed_range():
    assert iou(0, 10, 5, 15) == 5 / 15 and iou(0, 10, 20, 30) == 0
    pred = [{"category": "funny", "start": 10, "end": 40}, {"category": "sad", "start": 100, "end": 130},
            {"category": "funny", "start": 200, "end": 230}, {"category": "hype", "start": 500, "end": 520}]
    labels = {"project_id": "p", "reviewed_until": 400,
              "labels": [lab("funny", 12, 38), lab("sad", 98, 128), lab("sad", 198, 232), lab("rage", 300, 320, "missed")]}
    r = evaluate_one(pred, labels)
    assert r["detection"] == {"tp": 3, "fp": 0, "fn": 1}  # the hype at 500 s is past the reviewed range
    assert r["categories"]["funny"] == {"tp": 1, "fp": 1, "fn": 0}
    assert r["categories"]["sad"] == {"tp": 1, "fp": 0, "fn": 1}
    assert r["confusion"]["sad"] == {"sad": 1, "funny": 1} and r["confusion"]["rage"] == {"missed": 1}
    report = summarize([r], "rules")
    assert report["sad_or_rage_as_funny"] == 1
    assert report["categories"]["funny"]["precision"] == 0.5 and report["detection"]["recall"] == 0.75
    assert report["categories"]["hype"]["f1"] is None  # nothing labeled or predicted


def synthetic_project(projects_dir: Path) -> tuple[str, Path]:
    """A finished analysis (synthetic signals) + labels.json for its four moments."""
    store = ProjectStore(projects_dir)
    p = store.create("Синтетика", ProjectSource(kind=SourceKind.file), ProjectMetadata(title="Синтетика", duration_s=N))
    p.status = ProjectStatus.ready
    store.save(p)
    timeline = synthetic_timeline()
    cols = {k: np.asarray(v) for k, v in timeline["columns"].items()}
    sl = slice(DEATH_T - 2, DEATH_T + 12)
    cols["chat_ratio"][sl], cols["chat_z"][sl] = 6.0, 9.0
    cols["emote_sad"][sl], cols["chat_mix_sad"][sl] = 1.0, 1.0
    cols["sent_neg"][DEATH_T - 2:DEATH_T + 4] = 0.8
    timeline["columns"] = {k: v.tolist() for k, v in cols.items()}
    cache = StepStore(Path(p.dir))
    cache.save("timeline", "x", timeline)
    cache.save("transcribe", "x", synthetic_transcript())
    cache.save("chat", "x", {"has_chat": True, "columns": {}})
    labels = {"v": 1, "project_id": p.id, "reviewed_until": N, "rejected": [],
              "labels": [lab("funny", FUNNY_T - 15, FUNNY_T + 15), lab("rage", RAGE_T - 15, RAGE_T + 15),
                         lab("sad", SAD_T - 15, SAD_T + 15), lab("sad", DEATH_T - 15, DEATH_T + 15)]}
    path = Path(p.dir) / "labels.json"
    path.write_text(json.dumps(labels), encoding="utf-8")
    return p.id, path


def test_quality_floor_on_synthetic_vod(projects_dir):
    """Rules alone: every labeled moment found, right category, and the F-spam death is not funny."""
    _, path = synthetic_project(projects_dir)
    report = summarize([evaluate_one(predict(path, "rules"), json.loads(path.read_text(encoding="utf-8")))], "rules")
    assert report["detection"]["recall"] == 1.0
    assert report["sad_or_rage_as_funny"] == 0
    for cat in ("funny", "rage", "sad"):
        assert report["categories"][cat]["recall"] == 1.0, (cat, report["confusion"])


def test_cli_writes_a_report_and_ai_mode_uses_the_model(projects_dir, capsys):
    _, path = synthetic_project(projects_dir)
    assert eval_main([str(path), "--mode", "rules"]) == 0
    out = capsys.readouterr().out
    assert "detection" in out and "sad/rage labeled, predicted funny: 0" in out
    report = json.loads((path.parent / "eval-report-rules.json").read_text(encoding="utf-8"))
    assert report["vods"] == 1 and report["mode"] == "rules"

    ai = FakeAI(answers=lambda u: {"category": "hype"})
    moments = predict(path, "ai", ai)
    assert ai.calls > 0 and moments and all(m["source"] == "llm" and m["category"] == "hype" for m in moments)
    assert not (path.parent / "analysis" / "classify.json").exists()  # evaluation writes nothing


def test_missed_moment_is_a_real_moment_and_labels_export(projects_dir):
    pid, _ = synthetic_project(projects_dir)
    with TestClient(create_app(token=TOKEN, projects_dir=projects_dir), headers={"X-Engine-Token": TOKEN}) as c:
        assert c.post(f"/projects/{pid}/moments/rescore", json={}).status_code == 200
        moments = c.get(f"/projects/{pid}/moments").json()["moments"]
        auto = [m for m in moments if m["source"] != "manual"]
        assert c.post(f"/projects/{pid}/moments/manual", json={"start": 400, "end": 399, "category": "funny"}).status_code == 400
        added = c.post(f"/projects/{pid}/moments/manual", json={"start": 400, "end": 425, "category": "hype"}).json()
        assert added["id"] == "manual-400" and added["source"] == "manual" and added["title"]
        c.patch(f"/projects/{pid}/moments/{added['id']}", json={"selected": True})
        c.patch(f"/projects/{pid}/moments/{auto[0]['id']}", json={"vote": 1})
        c.patch(f"/projects/{pid}/moments/{auto[1]['id']}", json={"vote": -1})
        other = next(x for x in ("funny", "rage", "sad") if x != auto[2]["category"])
        c.patch(f"/projects/{pid}/moments/{auto[2]['id']}", json={"category": other})

        # re-scoring keeps the hand-marked moment and its edits
        listing = c.post(f"/projects/{pid}/moments/rescore", json={}).json()
        kept = next(m for m in listing["moments"] if m["id"] == "manual-400")
        assert kept["selected"] and kept["category"] == "hype"

        res = c.post(f"/projects/{pid}/labels", json={"reviewed_until": 590}).json()
        data = json.loads(Path(res["path"]).read_text(encoding="utf-8"))
        kinds = sorted(x["kind"] for x in data["labels"])
        assert kinds == ["confirmed", "missed", "relabeled"] and len(data["rejected"]) == 1
        assert res["positives"] == 3 and data["reviewed_until"] == 590

        after = c.delete(f"/projects/{pid}/moments/manual/manual-400").json()
        assert all(m["id"] != "manual-400" for m in after["moments"])
        assert c.delete(f"/projects/{pid}/moments/manual/manual-400").status_code == 404
