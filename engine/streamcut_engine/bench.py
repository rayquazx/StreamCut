"""Analysis benchmark: runs the real pipeline on a copy of a project and prints time per step.

  python -m streamcut_engine.bench <project folder | project id> [--device auto|cuda|cpu]
                                   [--model small|medium|turbo] [--warm] [--llm] [--out bench.json]

The project must have its source ready (audio.wav, chat). Its project.json, audio.wav and chat are
copied to a temporary folder, the original is never touched. Cold by default (no analysis cache);
--warm also copies analysis/ (shows what a re-run costs). --llm classifies with the local model
from Settings (Ollama), otherwise the rules decide (no network, repeatable).
From the repo root: npm run bench -- <project folder> --device cuda
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .analysis.pipeline import AnalysisService
from .detect.moments import MomentService
from .projects import ProjectStore
from .schemas import AnalysisPerf, WhisperModelName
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m streamcut_engine.bench", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="project folder or id")
    ap.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    ap.add_argument("--model", choices=[m.value for m in WhisperModelName], default="small")
    ap.add_argument("--warm", action="store_true", help="keep the analysis cache")
    ap.add_argument("--llm", action="store_true", help="classify with the local model from Settings")
    ap.add_argument("--out", type=Path, help="result JSON (default: bench-<date>.json in the current folder)")
    args = ap.parse_args(argv)

    src = _find_project(args.project)
    with tempfile.TemporaryDirectory(prefix="streamcut-bench-") as tmp:
        root = Path(tmp)
        pid = _copy(src, root, args.warm)
        perf = asyncio.run(_run(root, pid, args.model, args.device, args.llm))
    print(format_perf(perf))
    out = args.out or Path(f"bench-{time.strftime('%Y%m%d-%H%M%S')}.json")
    out.write_text(json.dumps({"project": src.name, "device": args.device, "warm": args.warm,
                               **perf.model_dump(mode="json")}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
