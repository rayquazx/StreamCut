"""File + stderr logging. Electron passes --log-dir (its app logs folder)."""

from __future__ import annotations

import logging
import logging.handlers
import re
from pathlib import Path

_TOKEN_RE = re.compile(r"(token=)[^&\s\"']+")


class RedactTokenFilter(logging.Filter):
    """Mask auth tokens (e.g. the WebSocket ?token= query) before they reach any log."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "token=" in message:
            record.msg = _TOKEN_RE.sub(r"\1***", message)
            record.args = None
        return True


def setup_logging(log_dir: Path | None, level: int = logging.INFO) -> Path | None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    redact = RedactTokenFilter()

    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    stream.addFilter(redact)
    root.addHandler(stream)

    if log_dir is None:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "engine.log"
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(redact)
    root.addHandler(file_handler)
    return log_file
