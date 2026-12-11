"""Phase 5: compilations — clips of any projects in one video, chapters, stream copy vs re-encode."""

import json
import subprocess
import time
from pathlib import Path

from streamcut_engine.compilation.service import (
    Part,
    can_copy,
    chapters_text,
    ffmetadata,
    frame_for,
    join_graph,
    starts,
)
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.schemas.compilation import CompilationClip

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401
from .test_export import exp, probe  # noqa: F401


def wait_compilation(c, cid, timeout=240):
    deadline = time.time() + timeout
    while time.time() < deadline:
        item = next(x for x in c.get("/compilations").json() if x["id"] == cid)
        if item["status"] not in ("queued", "running"):
            return item
        time.sleep(0.3)
    raise AssertionError("compilation did not finish")


def chapters_of(path: Path) -> list[dict]:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_chapters", "-of", "json", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stdout
    return json.loads(out)["chapters"]


def clip(title, at, cat="funny"):
    return CompilationClip(project_id="p", moment_id=title, title=title, category=cat, duration=20, at=at)


def test_timeline_chapters_and_frames():
    assert starts([2, 20, 30], 0) == [0, 2, 22]
    assert starts([2, 20, 30], 0.5) == [0, 1.5, 21.0]
    clips = [clip("Первый", 2.0), clip("Второй", 22.0), clip("Третий", 3725.0)]
    # the intro belongs to the first chapter: YouTube wants the first one at 0:00
    assert chapters_text(clips) == "0:00 Первый\n0:22 Второй\n1:02:05 Третий\n"
    meta = ffmetadata("Лучшее; за = неделю", clips, 3800.0)
    assert meta.startswith(";FFMETADATA1\ntitle=Лучшее\\; за \\= неделю\n")
    assert meta.count("[CHAPTER]") == 3 and "START=22000\nEND=3725000" in meta and meta.rstrip().endswith("title=Третий")
    # the frame: the chosen aspect, or the first clip's, by the short side
    assert frame_for("auto", (540, 960), "1080p") == (1080, 1920)
    assert frame_for("16:9", (1080, 1920), "1080p") == (1920, 1080)
    assert frame_for("1:1", (1080, 1920), "4k") == (2160, 2160)


def test_copy_only_when_the_parts_match():
    base = {"w": 1080, "h": 1920, "fps": "30/1", "vcodec": "h264", "profile": "High", "pix": "yuv420p",
            "acodec": "aac", "rate": "48000", "channels": 2, "duration": 2.0}
    a = Part(Path("a.mp4"), 2.0, dict(base), "CPU")
    b = Part(Path("b.mp4"), 5.0, dict(base, duration=5.0), "CPU")
    assert can_copy([a, b], (1080, 1920), "none")
    assert not can_copy([a, b], (1080, 1920), "fade")
    assert not can_copy([a, b], (1920, 1080), "none")
    assert not can_copy([a, Part(b.path, 5.0, dict(base, fps="60/1"), "CPU")], (1080, 1920), "none")
    assert not can_copy([a, Part(b.path, 5.0, dict(base), "NVENC")], (1080, 1920), "none")
    assert not can_copy([a, Part(b.path, 5.0, dict(base, acodec=None), "CPU")], (1080, 1920), "none")
    # crossfades: each offset = where the previous parts end minus the overlaps
    g = join_graph([a, b, a], (1080, 1920), 30, 0.5)
    assert "xfade=transition=fade:duration=0.5:offset=1.500[x1]" in g
    assert "xfade=transition=fade:duration=0.5:offset=6.000[vout]" in g and "acrossfade=d=0.5[aout]" in g
    # another aspect: fitted on a blurred fill; silence for a part without sound
    g = join_graph([a, Part(b.path, 5.0, dict(base, w=1920, h=1080, acodec=None), "CPU")], (1080, 1920), 30, 0)
    assert "boxblur" in g and "anullsrc=r=48000:cl=stereo,atrim=0:5.000[a1]" in g and "concat=n=2:v=1:a=1" in g


def test_compilation_stream_copy_with_intro_and_chapters(exp):
    c, pid, ids = exp
    assert c.post("/compilations", json={"title": "x", "clips": []}).json()["code"] == "compilation_empty"
    body = {"title": "Лучшее за неделю", "clips": [{"project_id": pid, "moment_id": ids[1]},
                                                    {"project_id": pid, "moment_id": ids[0]},
                                                    {"project_id": pid, "moment_id": ids[1]}],  # a repeat is dropped
            "loudnorm": False, "intro": True, "transition": "none"}
    started = c.post("/compilations", json=body)
    assert started.status_code == 200, started.text
    cid = started.json()["id"]
    assert [x["moment_id"] for x in started.json()["clips"]] == [ids[1], ids[0]]
    done = wait_compilation(c, cid)
    assert done["status"] == "done", done
    assert done["reencoded"] is False  # same encoder and parameters: joined by stream copy
    f = Path(done["file"])
    assert f.name == "Лучшее_за_неделю.mp4" and f.parent.name == "компиляции"
    assert abs(done["duration"] - 6.0) < 0.3
    assert abs(float(probe(f)["format"]["duration"]) - 6.0) < 0.3
    assert [round(x["at"], 1) for x in done["clips"]] == [2.0, 4.0]
    assert [ch["tags"]["title"] for ch in chapters_of(f)] == [x["title"] for x in done["clips"]]
    text = Path(done["chapters_file"]).read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("0:00 ") and text.splitlines()[1].startswith("0:04 ")
    caption = Path(done["caption_file"]).read_text(encoding="utf-8")
    assert caption.startswith("Лучшее за неделю\n\n0:00 ") and "#" in caption
    assert not list(f.parent.glob(".*.parts")) and not list(f.parent.glob("*.part*"))  # temp files cleaned


def test_compilation_crossfade_reencodes_into_another_format(exp):
    c, pid, ids = exp
    body = {"title": "Fade", "clips": [{"project_id": pid, "moment_id": m} for m in ids],
            "loudnorm": False, "intro": False, "transition": "fade", "format": "16:9"}
    cid = c.post("/compilations", json=body).json()["id"]
    done = wait_compilation(c, cid)
    assert done["status"] == "done", done
    assert done["reencoded"] is True
    info = probe(Path(done["file"]))
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1920, 1080)
    assert abs(float(info["format"]["duration"]) - 3.5) < 0.3  # 2 + 2 - 0.5 overlap
    assert [round(x["at"], 1) for x in done["clips"]] == [0.0, 1.5]
    # a forgotten record keeps its file
    assert c.delete(f"/compilations/{cid}").json() == []
    assert Path(done["file"]).is_file()


def test_pick_the_best_within_the_total_length(exp):
    c, pid, ids = exp
    picked = c.post("/compilations/pick", json={"top_n": 5, "max_total_s": 600}).json()
    assert {x["moment_id"] for x in picked["clips"]} == set(ids)
    scores = [x["score"] for x in picked["clips"]]
    assert scores == sorted(scores, reverse=True)
    one = c.post("/compilations/pick", json={"top_n": 1}).json()
    assert len(one["clips"]) == 1 and one["total_s"] == 2.0
    assert c.post("/compilations/pick", json={"category": "sad"}).json()["clips"] == []


def test_cancel_cleans_the_parts(exp):
    c, pid, ids = exp
    body = {"title": "Cancel me", "clips": [{"project_id": pid, "moment_id": m} for m in ids], "loudnorm": True}
    started = c.post("/compilations", json=body).json()
    assert c.post(f"/tasks/{started['task_id']}/cancel").status_code in (200, 202, 204)
    done = wait_compilation(c, started["id"])
    assert done["status"] == "cancelled" and done["file"] is None
    out = Path(c.app.state.compilations.output_dir())
    assert not list(out.glob(".*.parts"))
    assert c.delete(f"/compilations/{started['id']}").status_code == 200
