"""Entry point: `python -m streamcut_engine --port 8765 --token ... --log-dir ...`.

Started by Electron. The engine exits when its stdin closes, so it never
outlives the app (even if Electron crashes). Use --no-stdin-watch when
running it by hand.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
from pathlib import Path

import uvicorn

from . import __version__
from .logging_setup import setup_logging
from .main import create_app

log = logging.getLogger("streamcut_engine")


def _watch_stdin() -> None:
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except Exception:  # noqa: BLE001
        pass
    log.info("stdin closed (parent exited) - shutting down")
    os._exit(0)


def main() -> None:
    parser = argparse.ArgumentParser(prog="streamcut_engine")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default=os.environ.get("STREAMCUT_ENGINE_TOKEN"))
    parser.add_argument("--log-dir", type=Path, default=None)
    parser.add_argument("--no-stdin-watch", action="store_true")
    args = parser.parse_args()

    log_file = setup_logging(args.log_dir)
    log.info("StreamCut engine %s starting on %s:%s (log: %s)", __version__, args.host, args.port, log_file)
    if args.token is None:
        log.warning("no --token given: API is unauthenticated")

    if not args.no_stdin_watch:
        threading.Thread(target=_watch_stdin, daemon=True, name="stdin-watch").start()

    uvicorn.run(
        create_app(token=args.token),
        host=args.host,
        port=args.port,
        log_config=None,  # use our logging setup
        ws="websockets-sansio",
    )


if __name__ == "__main__":
    main()
