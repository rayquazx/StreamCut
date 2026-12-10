"""Phase 5: several platforms at once, «export all approved», presets <-> safe zones, «trim to the limit»."""

from pathlib import Path

from streamcut_engine.export.fit import fit_end, words_between
from streamcut_engine.export.naming import render_name
from streamcut_engine.schemas.composition import SafePlatform

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401
from .test_export import exp, probe, wait_export  # noqa: F401


def test_platform_name_variable():
    assert render_name("{номер}_{площадка}_{тема}", index=2, title="x", category="", project="", ext="mp4",
                       platform="YouTube Shorts") == "02_YouTube_Shorts_x.mp4"
    assert render_name("{n}_{platform}", index=1, title="x", category="", project="", ext="mp4") == "01_.mp4"


def test_fit_end_lands_in_the_longest_pause_before_the_limit():
    words = [(0.0, 0.4), (0.5, 0.9), (1.0, 1.4), (2.4, 2.8), (2.85, 3.3), (3.35, 4.0)]
    # pauses before the limit 3.5: after 1.4 (1.0 s) is the longest -> end just after it, never inside a word
    assert fit_end(words, 0.0, 3.5) == 1.4 + 0.25
    # a single word over the limit: end before it
    assert fit_end([(0.0, 0.3), (1.0, 9.0)], 0.0, 5.0) == 0.3 + 0.25
    # nobody speaks near the limit: the limit itself
    assert fit_end([(0.0, 0.3)], 0.0, 50.0) == 50.0
    assert fit_end([], 10.0, 70.0) == 70.0
    segs = [{"words": [{"s": 1, "e": 2, "w": "a"}, {"s": 5, "e": 6, "w": "b"}]}, {"words": [{"s": 9, "e": 10, "w": "c"}]}]
    assert words_between(segs, 4.5, 9.5) == [(5.0, 6.0), (9.0, 10.0)]


def test_several_platforms_render_into_subfolders(exp):
    c, pid, ids = exp
    es = c.get(f"/projects/{pid}/export/settings").json()
    c.put(f"/projects/{pid}/export/settings", json=es | {"targets": ["tiktok", "shorts"], "loudnorm": False,
                                                          "name_template": "{номер}_{площадка}"})
    s = c.get(f"/projects/{pid}/export").json()
    # clip by clip, platforms in the order they were picked
    assert [j["key"] for j in s["jobs"]] == [f"{ids[0]}@tiktok", f"{ids[0]}@shorts", f"{ids[1]}@tiktok", f"{ids[1]}@shorts"]
    assert [j["index"] for j in s["jobs"]] == [1, 1, 2, 2]
    assert c.post(f"/projects/{pid}/export", json={}).status_code == 200
    c.post(f"/projects/{pid}/export/{ids[1]}@tiktok/cancel")  # one platform's file only
    s = wait_export(c, pid, 240)
    assert [j["status"] for j in s["jobs"]] == ["done", "done", "cancelled", "done"]
    files = {j["key"]: Path(j["file"]) for j in s["jobs"] if j["file"]}
    out = Path(s["output_dir"])
    assert files[f"{ids[0]}@tiktok"] == out / "TikTok" / "01_TikTok.mp4"
    assert files[f"{ids[0]}@shorts"] == out / "YouTube_Shorts" / "01_YouTube_Shorts.mp4"
    # the platform's caption next to each file
    shorts_job = next(j for j in s["jobs"] if j["key"] == f"{ids[0]}@shorts")
    assert Path(shorts_job["caption_file"]) == out / "YouTube_Shorts" / "01_YouTube_Shorts.txt"
    assert "#shorts" in Path(shorts_job["caption_file"]).read_text(encoding="utf-8")
    # each file has its preset's own format: Shorts 60 fps, TikTok 30 fps
    rate = lambda f: next(x for x in probe(f)["streams"] if x["codec_type"] == "video")["r_frame_rate"]  # noqa: E731
    assert (rate(files[f"{ids[0]}@shorts"]), rate(files[f"{ids[0]}@tiktok"])) == ("60/1", "30/1")
    # retry the cancelled platform file: the others keep their results
    c.post(f"/projects/{pid}/export/{ids[1]}@tiktok/retry")
    s = wait_export(c, pid, 240)
    assert all(j["status"] == "done" for j in s["jobs"])
    retried = next(j for j in s["jobs"] if j["key"] == f"{ids[1]}@tiktok")
    assert Path(retried["file"]) == out / "TikTok" / "02_TikTok.mp4"


def test_safe_zones_follow_the_preset_unless_picked_by_hand(exp):
    c, pid, _ = exp
    store = c.app.state.projects
    es = c.get(f"/projects/{pid}/export/settings").json()
    assert store.load(pid).composition.safe_platform.value == "tiktok"
    c.put(f"/projects/{pid}/export/settings", json=es | {"preset": "reels"})
    assert store.load(pid).composition.safe_platform.value == "reels"
    p = store.load(pid)
    p.composition.safe_platform = SafePlatform.shorts  # the user picked other zones in Composition
    store.save(p)
    c.put(f"/projects/{pid}/export/settings", json=es | {"preset": "tiktok"})
    assert store.load(pid).composition.safe_platform.value == "shorts"


def test_export_all_approved_runs_only_what_is_missing(exp):
    c, pid, ids = exp
    summary = c.get("/exports/approved").json()
    assert summary["clips"] == 2 and summary["pending"] == 2
    assert [(x["project_id"], x["status"]) for x in summary["projects"]] == [(pid, "pending")]
    started = c.post("/exports/all", json={"targets": ["reels"]}).json()
    assert started["projects"][0]["status"] == "started" and started["projects"][0]["task_id"]
    es = c.get(f"/projects/{pid}/export/settings").json()
    assert (es["preset"], es["targets"]) == ("reels", [])  # one platform = an ordinary preset
    wait_export(c, pid, 240)
    summary = c.get("/exports/approved").json()
    assert summary["pending"] == 0 and summary["projects"][0]["status"] == "done"
    again = c.post("/exports/all", json={}).json()
    assert again["projects"][0]["status"] == "done"  # nothing rendered twice


def test_trim_to_the_platform_limit(exp):
    c, pid, ids = exp
    m = next(x for x in c.get(f"/projects/{pid}/moments").json()["moments"] if x["id"] == ids[0])
    c.patch(f"/projects/{pid}/moments/{ids[0]}", json={"end": m["start"] + 75})
    es = c.get(f"/projects/{pid}/export/settings").json()
    c.put(f"/projects/{pid}/export/settings", json=es | {"preset": "reels"})
    p = c.app.state.projects.load(pid)
    assert c.app.state.export._max_duration(p.export) == 180
    # a tighter limit through the API (the presets' limits are minutes long)
    r = c.post(f"/projects/{pid}/clips/{ids[0]}/fit", json={"max_s": 30})
    assert r.status_code == 200, r.text
    job = next(j for j in r.json()["jobs"] if j["moment_id"] == ids[0])
    assert job["duration"] <= 30
    assert job["max_duration_s"] == 180 and not job["too_long"]
