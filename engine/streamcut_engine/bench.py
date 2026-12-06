"""Analysis benchmark: runs the real pipeline on a copy of a project and prints time per step.

  python -m streamcut_engine.bench <project folder | project id> [--device auto|cuda|cpu]
                                   [--model small|medium|turbo] [--warm] [--shared] [--llm] [--out bench.json]

The project must have its source ready (audio.wav, chat). Its project.json, audio.wav and chat are
copied to a temporary folder, the original is never touched. Cold by default (no analysis cache,
an empty shared cache); --warm also copies analysis/ (shows what a re-run costs); --shared uses the
app's shared cache (the same VOD analysed again in a new project). --llm classifies with the local model
from Settings (Ollama), otherwise the rules decide (no network, repeatable).
From the repo root: npm run bench -- <project folder> --device cuda

Export benchmark: the same clips rendered with each encoder (the real export path: composition,
subtitles, loudness), on a copy of the project; the video is read in place, outputs go to a temp folder.

  python -m streamcut_engine.bench export <project> [--encoders auto,cpu] [--clips 3]
                                   [--codec h264|hevc] [--resolution 1080p|4k] [--fps 30|60] [--out file.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .analysis.pipeline import AnalysisService
from .detect.moments import MomentService
from .projects import ProjectStore
from .schemas import AnalysisPerf, MomentEdit, WhisperModelName
from .settings import SettingsStore
from .tasks import TaskManager


def _find_project(arg: str) -> Path:
    path = Path(arg)
    if (path / "project.json").is_file():
        return path
    from .settings import SettingsStore

    candidate = SettingsStore().projects_dir() / arg
    if (candidate / "project.json").is_file():
        return candidate
    raise SystemExit(f"no project.json in {arg} (give a project folder or id)")


def _copy(src: Path, root: Path, warm: bool) -> str:
    store = ProjectStore(src.parent)
    p = store.load(src.name)
    dst = root / p.id
    dst.mkdir(parents=True)
    shutil.copy2(src / "project.json", dst / "project.json")
    for rel in (p.paths.audio, p.paths.chat):
        f = store.resolve(p, rel)
        if f is not None and f.is_file():
            target = dst / rel if not Path(rel).is_absolute() else dst / f.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
    if warm and (src / "analysis").is_dir():
        shutil.copytree(src / "analysis", dst / "analysis")
    return p.id


def format_perf(perf: AnalysisPerf) -> str:
    rows = [f"media {perf.media_s / 60:.1f} min, total {perf.total_s:.1f} s "
            f"(x{perf.media_s / perf.total_s:.1f} realtime), peak RAM {perf.peak_rss_mb or 0:.0f} MB, "
            f"model {perf.model}" + (f", batch {perf.batch_size}" if perf.batch_size else "")]
    rows.append(f"{'step':<12}{'seconds':>10}{'device':>16}{'x realtime':>12}")
    for name, s in perf.steps.items():
        rtf = f"{s.rtf:.1f}" if s.rtf is not None else "-"
        rows.append(f"{name:<12}{s.seconds:>10.1f}{(s.device or '-'):>16}{rtf:>12}")
    return "\n".join(rows)


async def _run(root: Path, project_id: str, model: str, device: str, llm: bool) -> AnalysisPerf:
    store = ProjectStore(root)
    svc = AnalysisService(store, TaskManager(), MomentService(store))
    svc.ai_device = lambda: device
    if llm:
        from .llm import LlmKeys, resolve
        from .settings import SettingsStore

        settings = SettingsStore().current
        svc.classifier = lambda: resolve(settings, LlmKeys())[0]

    def progress(value: float, message: str = "", *, stage: str | None = None, **_: object) -> None:
        print(f"\r{stage or '':<12}{value * 100:5.1f} %", end="", file=sys.stderr, flush=True)

    await svc._job(project_id, model)(progress)
    print(file=sys.stderr)
    p = store.load(project_id)
    if p.analysis is None or p.analysis.perf is None:
        raise SystemExit("analysis finished without performance data")
    return p.analysis.perf


def _copy_for_export(src: Path, root: Path) -> str:
    """project.json (video path made absolute) + analysis results + assets; never the video itself."""
    store = ProjectStore(src.parent)
    p = store.load(src.name)
    video = store.resolve(p, p.paths.video)
    if video is None or not video.is_file():
        raise SystemExit("the export benchmark needs the full video (fast-mode projects: download it first)")
    dst = root / p.id
    shutil.copytree(src / "analysis", dst / "analysis",
                    ignore=shutil.ignore_patterns("proxies", "previews", "thumbs", "*.partial*", "analysis_bak*"))
    if (src / "assets").is_dir():
        shutil.copytree(src / "assets", dst / "assets")
    shutil.copy2(src / "project.json", dst / "project.json")
    copy = ProjectStore(root)
    q = copy.load(p.id)
    q.paths.video = str(video.resolve())
    copy.save(q, touch=False)
    return p.id


def _pick_clips(app, project_id: str, count: int) -> list[str]:
    """The project's selected clips (else the best-scored moments), at most `count`, as the batch."""
    moments = app.state.moments.list(project_id).moments
    chosen = [m for m in moments if m.selected] or sorted(moments, key=lambda m: -m.score)
    ids = [m.id for m in chosen[:count]]
    if not ids:
        raise SystemExit("the project has no moments: analyse it first")
    store = app.state.projects
    p = store.load(project_id)
    for mid in ids:
        p.moment_edits.setdefault(mid, MomentEdit()).selected = True
    store.save(p, touch=False)
    return ids


async def _export_runs(root: Path, project_id: str, args: argparse.Namespace) -> list[dict[str, object]]:
    from .main import create_app

    app = create_app(token="bench", projects_dir=root)
    ids = _pick_clips(app, project_id, args.clips)
    store = app.state.projects
    p = store.load(project_id)
    p.export = p.export.model_copy(update={"preset": "custom", "container": "mp4", "codec": args.codec,
                                           "resolution": args.resolution, "fps": args.fps})
    store.save(p, touch=False)
    runs = []
    for pref in args.encoders.split(","):
        settings = app.state.settings
        settings.put(settings.current.model_copy(update={"encoder": pref.strip()}))
        started = time.monotonic()
        state = app.state.export.start(project_id, ids)
        assert state.task_id
        await app.state.tasks.wait(state.task_id)
        wall = time.monotonic() - started
        jobs = app.state.export.state(project_id).jobs
        failed = [j for j in jobs if j.status != "done"]
        if failed:
            raise SystemExit(f"{pref}: {failed[0].moment_id} {failed[0].status}: {failed[0].error}")
        out_s = sum(j.duration for j in jobs)
        runs.append({
            "preference": pref, "encoder": jobs[0].encoder, "fell_back": any(j.fell_back for j in jobs),
            "clips": len(jobs), "output_s": round(out_s, 1), "wall_s": round(wall, 1),
            "speed": round(out_s / wall, 2) if wall > 0 else None,
            "per_clip": [{"id": j.moment_id, "seconds": j.seconds, "speed": j.speed} for j in jobs],
        })
        print(f"{pref}: done in {wall:.1f} s", file=sys.stderr)
    await app.state.tasks.shutdown()
    return runs


def format_export(runs: list[dict[str, object]]) -> str:
    rows = [f"{'encoder':<18}{'clips':>6}{'output s':>10}{'wall s':>9}{'x realtime':>12}"]
    for r in runs:
        name = f"{r['encoder']}{' (fell back)' if r['fell_back'] else ''}"
        rows.append(f"{name:<18}{r['clips']:>6}{r['output_s']:>10}{r['wall_s']:>9}{r['speed'] or '-':>12}")
    return "\n".join(rows)


def export_main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m streamcut_engine.bench export", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="project folder or id (analysed, with the full video)")
    ap.add_argument("--encoders", default="auto,cpu", help="comma list of auto | nvenc | amf | qsv | videotoolbox | cpu")
    ap.add_argument("--clips", type=int, default=3)
    ap.add_argument("--codec", choices=["h264", "hevc"], default="h264")
    ap.add_argument("--resolution", choices=["1080p", "4k"], default="1080p")
    ap.add_argument("--fps", type=int, choices=[30, 60], default=30)
    ap.add_argument("--out", type=Path, help="result JSON (default: bench-export-<date>.json)")
    args = ap.parse_args(argv)

    src = _find_project(args.project)
    with tempfile.TemporaryDirectory(prefix="streamcut-bench-") as tmp:
        root = Path(tmp)
        user_settings = SettingsStore().path  # same GPU choice / limits as the app, never written back
        settings_copy = root / "settings.json"
        if user_settings.is_file():
            shutil.copy2(user_settings, settings_copy)
        os.environ.update({"STREAMCUT_SETTINGS_FILE": str(settings_copy), "STREAMCUT_EXPORT_DIR": str(root / "out"),
                           "STREAMCUT_OFFLINE": "1", "STREAMCUT_LLM": "off"})
        pid = _copy_for_export(src, root / "projects")
        runs = asyncio.run(_export_runs(root / "projects", pid, args))
    print(format_export(runs))
    out = args.out or Path(f"bench-export-{time.strftime('%Y%m%d-%H%M%S')}.json")
    out.write_text(json.dumps({"project": src.name, "codec": args.codec, "resolution": args.resolution, "fps": args.fps,
                               "runs": runs}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["export"]:
        return export_main(argv[1:])
    ap = argparse.ArgumentParser(prog="python -m streamcut_engine.bench", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="project folder or id")
    ap.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    ap.add_argument("--model", choices=[m.value for m in WhisperModelName], default="small")
    ap.add_argument("--warm", action="store_true", help="keep the analysis cache")
    ap.add_argument("--shared", action="store_true", help="use the app's shared analysis cache (default: an empty one)")
    ap.add_argument("--llm", action="store_true", help="classify with the local model from Settings")
    ap.add_argument("--out", type=Path, help="result JSON (default: bench-<date>.json in the current folder)")
    args = ap.parse_args(argv)

    src = _find_project(args.project)
    with tempfile.TemporaryDirectory(prefix="streamcut-bench-") as tmp:
        root = Path(tmp)
        if not args.shared:  # otherwise a VOD analysed before is "cold" only by name
            os.environ["STREAMCUT_ANALYSIS_CACHE_DIR"] = str(root / "shared-cache")
        pid = _copy(src, root / "projects", args.warm)
        perf = asyncio.run(_run(root / "projects", pid, args.model, args.device, args.llm))
    print(format_perf(perf))
    out = args.out or Path(f"bench-{time.strftime('%Y%m%d-%H%M%S')}.json")
    out.write_text(json.dumps({"project": src.name, "device": args.device, "warm": args.warm, "shared": args.shared,
                               **perf.model_dump(mode="json")}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
