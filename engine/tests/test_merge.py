"""Gluing two moments into one clip: the gap is a cut, undo puts the originals back."""

from fastapi.testclient import TestClient

from streamcut_engine.main import create_app
from streamcut_engine.projects import ProjectStore

from .conftest import TOKEN
from .test_eval import synthetic_project


def _add(c, pid, start, end, cat="funny"):
    return c.post(f"/projects/{pid}/moments/manual", json={"start": start, "end": end, "category": cat}).json()["id"]


def test_merge_cuts_the_gap_moves_selection_and_undo_restores(projects_dir):
    pid, _ = synthetic_project(projects_dir)
    with TestClient(create_app(token=TOKEN, projects_dir=projects_dir), headers={"X-Engine-Token": TOKEN}) as c:
        assert c.post(f"/projects/{pid}/moments/rescore", json={}).status_code == 200
        a, b = _add(c, pid, 440, 460, "sad"), _add(c, pid, 400, 425, "hype")
        for mid in (a, b):
            c.patch(f"/projects/{pid}/moments/{mid}", json={"selected": True})

        merged = c.post(f"/projects/{pid}/moments/merge", json={"ids": [a, b]}).json()
        assert merged["id"] == "merged-400" and merged["merged_from"] == [b, a], "in time order"
        assert (merged["start"], merged["end"]) == (400, 460) and merged["selected"]
        p = ProjectStore(projects_dir).load(pid)
        assert [(x.start, x.end) for x in p.clip_edits[merged["id"]].cuts] == [(425, 440)]
        listing = {m["id"]: m for m in c.get(f"/projects/{pid}/moments").json()["moments"]}
        assert not listing[a]["selected"] and not listing[b]["selected"], "the parts leave the selection"

        labels = c.post(f"/projects/{pid}/labels", json={}).json()
        stored = (projects_dir / pid / "labels.json").read_text(encoding="utf-8")
        assert labels["positives"] >= 2 and "merged-400" not in stored, "a glued clip is not a missed moment"

        c.delete(f"/projects/{pid}/moments/manual/{merged['id']}")
        listing = {m["id"]: m for m in c.get(f"/projects/{pid}/moments").json()["moments"]}
        assert merged["id"] not in listing and listing[a]["selected"] and listing[b]["selected"]
        assert merged["id"] not in ProjectStore(projects_dir).load(pid).clip_edits


def test_merge_overlap_has_no_cut_and_limits(projects_dir):
    pid, _ = synthetic_project(projects_dir)
    with TestClient(create_app(token=TOKEN, projects_dir=projects_dir), headers={"X-Engine-Token": TOKEN}) as c:
        assert c.post(f"/projects/{pid}/moments/rescore", json={}).status_code == 200
        a, b, far = _add(c, pid, 400, 425), _add(c, pid, 420, 445), _add(c, pid, 500, 570)
        merged = c.post(f"/projects/{pid}/moments/merge", json={"ids": [a, b]}).json()
        assert (merged["start"], merged["end"]) == (400, 445)
        assert ProjectStore(projects_dir).load(pid).clip_edits[merged["id"]].cuts == []

        too_long = c.post(f"/projects/{pid}/moments/merge", json={"ids": [a, far]})
        assert too_long.status_code == 400 and too_long.json()["code"] == "merge_too_long"
        assert too_long.json()["params"] == {"seconds": 95, "max": 90}
        assert c.post(f"/projects/{pid}/moments/merge", json={"ids": [a, a]}).status_code == 400
        assert c.post(f"/projects/{pid}/moments/merge", json={"ids": [a, "nope"]}).status_code == 404
        assert c.post(f"/projects/{pid}/moments/merge", json={"ids": [a]}).status_code == 422
