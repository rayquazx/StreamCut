"""Stage 7: export commands per preset, crash handling, monitor without GPU, cache, folders, GPUs, updates."""

import threading
import time
from pathlib import Path

import psutil
import pytest

from streamcut_engine import cache
from streamcut_engine.composition.render import RenderSpec
from streamcut_engine.export.command import export_args, load_presets, out_size, video_kbps
from streamcut_engine.media import encoders, gpus
from streamcut_engine.projects import ProjectStore
from streamcut_engine.resources import governor
from streamcut_engine.resources import metrics
from streamcut_engine.schemas import ClipComposition, ExportSettings, LayoutKind
from streamcut_engine.updates import parse

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp  # noqa: F401
from .test_export import exp, wait_export  # noqa: F401


def _spec(tmp_path: Path, w=1080, h=1920) -> RenderSpec:
    return RenderSpec(video=tmp_path / "v.mp4", start=10, end=40, src_w=1920, src_h=1080, out_w=w, out_h=h,
                      layout=LayoutKind.clean, clip=ClipComposition())


@pytest.mark.parametrize("preset", [p.id for p in load_presets()])
@pytest.mark.parametrize("resolution", ["1080p", "4k"])
def test_export_command_for_every_preset(preset, resolution, tmp_path):
    p = next(x for x in load_presets() if x.id == preset)
    s = ExportSettings(preset=preset, container=p.container, codec=p.codec, resolution=resolution, fps=p.fps)
    enc = encoders.Encoder("h264_nvenc", "nvenc", "h264")
    args, dur, spec = export_args(_spec(tmp_path), s, enc, tmp_path / "o.part.mp4", audio_filter="loudnorm=I=-14")
    joined = " ".join(args)
    w, h = (2160, 3840) if resolution == "4k" else (1080, 1920)
    assert (spec.out_w, spec.out_h) == (w, h)
    assert f"scale={w}:{h}" in joined or f"={w}:{h}" in joined
    assert args[args.index("-c:v") + 1] == "h264_nvenc"
    assert args[args.index("-b:v") + 1] == f"{p.video_kbps[resolution]}k" == f"{video_kbps(s)}k"
    assert args[args.index("-r") + 1] == str(p.fps)
    assert "[afin]" in joined and "loudnorm=I=-14" in joined  # loudness inside the graph
    assert args[args.index("-c:a") + 1] == "aac" and "+faststart" in args
    assert args[-1].endswith("o.part.mp4") and dur == pytest.approx(30)


def test_export_command_webm_and_prores(tmp_path):
    webm = ExportSettings(preset="custom", container="webm", fps=60)
    args, _, _ = export_args(_spec(tmp_path), webm, encoders.cpu_encoder("vp9"), tmp_path / "o.webm")
    assert args[args.index("-c:v") + 1] == "libvpx-vp9" and args[args.index("-c:a") + 1] == "libopus"
    assert "+faststart" not in args and args[args.index("-b:v") + 1] == "12000k"  # custom 1080p x1.5 at 60 fps
    mov = ExportSettings(preset="custom", container="mov", codec="prores")
    args, _, _ = export_args(_spec(tmp_path), mov, encoders.cpu_encoder("prores"), tmp_path / "o.mov")
    assert args[args.index("-c:v") + 1] == "prores_ks"


def test_thread_limit_reaches_the_encoder_and_ffmpeg(tmp_path):
    governor.configure(25, None, "normal")
    s = ExportSettings(preset="custom", container="mp4")
    args, _, _ = export_args(_spec(tmp_path), s, encoders.cpu_encoder("h264"), tmp_path / "o.mp4", threads=governor.threads())
    assert args[args.index("-threads") + 1] == str(max(1, round(psutil.cpu_count() * 0.25)))


def test_out_size_by_short_side():
    assert out_size(1080, 1920, "4k") == (2160, 3840)
    assert out_size(1920, 1080, "1080p") == (1920, 1080)
    assert out_size(1080, 1080, "4k") == (2160, 2160)


def test_killed_ffmpeg_fails_the_clip_and_the_queue_goes_on(exp):  # noqa: F811
    c, pid, ids = exp
    killed = threading.Event()

    def killer():
        deadline = time.time() + 30
        while time.time() < deadline and not killed.is_set():
            for p in list(governor.labels()):
                try:
                    proc = psutil.Process(p)
                    if "-filter_complex" in " ".join(proc.cmdline()) and "[afin]" in " ".join(proc.cmdline()):
                        time.sleep(0.3)  # let it get going: not an encoder-init failure
                        proc.kill()
                        killed.set()
                        return
                except psutil.Error:
                    pass
            time.sleep(0.05)

    es = c.get(f"/projects/{pid}/export/settings").json()
    c.put(f"/projects/{pid}/export/settings", json=es | {"resolution": "4k"})  # slow enough to catch mid-render
    t = threading.Thread(target=killer)
    t.start()
    c.post(f"/projects/{pid}/export", json={})
    s = wait_export(c, pid, 300)
    t.join()
    assert killed.is_set()
    assert [j["status"] for j in s["jobs"]] == ["failed", "done"]
    assert s["jobs"][0]["error_code"] == "ffmpeg_failed" and not s["jobs"][0]["fell_back"]
    assert not list(Path(s["output_dir"]).glob("*.part*"))


def test_monitor_without_gpu_and_its_own_cost(monkeypatch):
    monkeypatch.setattr(metrics.shutil, "which", lambda _name: None)  # no nvidia-smi
    mon = metrics.Monitor(lambda: [Path.home()])
    snap = mon.sample()
    assert snap.gpu is None and snap.gpu_peak_5m is None and snap.cpu_peak_5m >= 0
    mon.start()
    time.sleep(metrics.INTERVAL_S * 3.5)
    latest = mon.latest()
    mon.stop()
    assert latest.taken_at > snap.taken_at
    assert latest.sampler_cpu_percent < 0.5  # the monitor itself must stay cheap


def test_gpu_classification_and_strict_choice(monkeypatch):
    assert gpus.classify("NVIDIA GeForce RTX 5070") == ("nvidia", "discrete")
    assert gpus.classify("AMD Radeon(TM) Graphics") == ("amd", "integrated")
    assert gpus.classify("AMD Radeon RX 7800 XT") == ("amd", "discrete")
    assert gpus.classify("Intel(R) UHD Graphics 620") == ("intel", "integrated")
    adapters = [gpus.GpuAdapter(name="NVIDIA GeForce RTX 4060 Laptop GPU", vendor="nvidia", kind="discrete"),
                gpus.GpuAdapter(name="Intel(R) Iris(R) Xe Graphics", vendor="intel", kind="integrated")]
    monkeypatch.setattr(gpus, "list_gpus", lambda: adapters)
    monkeypatch.setattr(encoders, "_probe", lambda _id: True)
    assert encoders.select("h264", "auto", "discrete").kind == "nvenc"
    assert encoders.select("h264", "auto", "integrated").kind == "qsv"
    monkeypatch.setattr(encoders, "_probe", lambda eid: eid != "h264_qsv")
    assert encoders.select("h264", "auto", "integrated").kind == "cpu"  # never the discrete one silently


def test_cache_shared_folder_size_clear_and_move(comp, projects_dir, tmp_path):  # noqa: F811
    c, pid, mid, _ = comp
    assert c.get(f"/projects/{pid}/clips/{mid}/preview?t=1").status_code == 200
    info = c.get("/cache").json()
    assert info["bytes"] > 0 and info["files"] > 0
    shared = tmp_path / "shared cache"
    task = c.post("/folders/move", json={"kind": "cache", "path": str(shared), "move": True}).json()
    deadline = time.time() + 20
    while time.time() < deadline and next(t for t in c.get("/tasks").json() if t["id"] == task["id"])["status"] != "done":
        time.sleep(0.1)
    assert c.get("/settings").json()["settings"]["cache_dir"] == str(shared)
    assert list((shared / pid / "previews").glob("*.jpg")), "previews moved to the shared folder"
    assert not (Path(ProjectStore(projects_dir).load(pid).dir) / "analysis" / "previews").exists()
    assert c.get("/cache").json()["path"] == str(shared)
    cleared = c.post("/cache/clear").json()
    assert not list((shared / pid / "previews").glob("*.jpg"))
    assert cleared["bytes"] < info["bytes"]
    assert (shared / pid / "crops").is_dir()  # face tracks are kept
    assert (Path(ProjectStore(projects_dir).load(pid).dir) / "analysis" / "scoring.json").is_file()  # analysis untouched


def test_versions_and_unconfigured_updates(client):
    assert parse("2.0.0-beta.1") < parse("v2.0.0-beta.2") < parse("2.0.0") < parse("2.0.1-beta.1")
    info = client.get("/updates/check").json()
    assert info["configured"] is False and info["has_update"] is False and info["current"]


def test_fragmented_mp4_is_indexed_on_import_and_the_original_kept(client, projects_dir, tmp_path):
    import json as _json
    import subprocess as _sp

    from streamcut_engine.media import ffmpeg as ff
    from streamcut_engine.media.tools import NO_WINDOW, find_tool

    from .conftest import TOKEN

    src = tmp_path / "obs recording.mp4"  # OBS 30+ / HLS style: fragmented MP4
    _sp.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30", "-f", "lavfi",
             "-i", "sine=frequency=440:sample_rate=44100", "-t", "4", "-c:v", "libx264", "-c:a", "aac",
             "-movflags", "frag_keyframe+empty_moov", str(src)], check=True, creationflags=NO_WINDOW)
    assert ff.is_fragmented_mp4(src)
    before = src.stat().st_size
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        r = client.post("/projects/from-file", json={"path": str(src)}).json()
        pid, tid = r["project"]["id"], r["task"]["id"]
        stages = set()
        while True:
            msg = _json.loads(ws.receive_text())
            if msg["type"] == "task" and msg["task"]["id"] == tid:
                stages.add(msg["task"]["stage"])
                if msg["task"]["status"] in ("done", "failed"):
                    assert msg["task"]["status"] == "done", msg["task"]
                    break
    assert "index" in stages
    p = ProjectStore(projects_dir).load(pid)
    assert p.paths.video == "source.mp4"
    indexed = Path(p.dir) / "source.mp4"
    assert indexed.is_file() and not ff.is_fragmented_mp4(indexed)
    assert src.is_file() and src.stat().st_size == before  # the user's file is untouched
