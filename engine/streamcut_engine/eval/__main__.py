"""Detection quality report.

  python -m streamcut_engine.eval <project>/labels.json [more labels.json ...] [--mode auto|rules|ai] [--out report.json]

labels.json comes from «Экспорт разметки» on the Moments screen. The analysis must be done (cached files are
reused, nothing is re-transcribed or written). --mode ai classifies with the local model from Settings (Ollama).
From the repo root: npm run eval -- <labels.json> --mode rules
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import MODES, IOU_MIN, evaluate_one, format_report, load_labels, predict, summarize


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m streamcut_engine.eval", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", nargs="+", type=Path, help="labels.json files (one per VOD)")
    ap.add_argument("--mode", choices=MODES, default="auto")
    ap.add_argument("--iou", type=float, default=IOU_MIN, help="minimum overlap to match (default 0.3)")
    ap.add_argument("--out", type=Path, help="report JSON (default: eval-report-<mode>.json next to the first file)")
    args = ap.parse_args(argv)

    client = None
    if args.mode == "ai":
        from ..llm import LlmKeys, resolve
        from ..settings import SettingsStore

        client, status = resolve(SettingsStore().current, LlmKeys())
        if client is None:
            print(f"no local model available ({status.reason}); start Ollama or use --mode rules", file=sys.stderr)
            return 2
        print(f"classifying with {client.name} / {client.model} ...", file=sys.stderr)

    results = []
    for path in args.labels:
        try:
            labels = load_labels(path)
            results.append(evaluate_one(predict(path, args.mode, client), labels, args.iou))
        except (OSError, ValueError, KeyError) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            return 1
    report = summarize(results, args.mode)
    out = args.out or args.labels[0].resolve().parent / f"eval-report-{args.mode}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(format_report(report))
    print(f"\nreport: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
