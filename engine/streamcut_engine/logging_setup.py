"""File + stderr logging. Electron passes --log-dir (its app logs folder)."""

from __future__ import annotations

import contextvars
import logging
import logging.handlers
import re
from pathlib import Path

_TOKEN_RE = re.compile(r"(token=)[^&\s\"']+")

# "<kind>:<task id>" of the background job a log line comes from ("-" outside jobs). Set by TaskManager;
# worker threads inherit it (run_in_thread copies the context), so one job can be followed across the log.
log_job: contextvars.ContextVar[str] = contextvars.ContextVar("log_job", default="-")


class JobFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.job = log_job.get()
        return True


# Values that must never reach a log (the user's API key); filled at run time.
_secrets: set[str] = set()


def register_secret(value: str) -> None:
    if len(value) >= 8:  # shorter strings would mask ordinary words
        _secrets.add(value)


class RedactTokenFilter(logging.Filter):
    """Mask auth tokens (the WebSocket ?token= query) and registered secrets before they reach any log."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        masked = _TOKEN_RE.sub(r"\1***", message) if "token=" in message else message
        for secret in _secrets:
            if secret in masked:
                masked = masked.replace(secret, "***")
        if masked != message:
            record.msg = masked
            record.args = None
        return True


def setup_logging(log_dir: Path | None, level: int = logging.INFO) -> Path | None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [%(job)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    redact = RedactTokenFilter()
    job = JobFilter()

    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    stream.addFilter(redact)
    stream.addFilter(job)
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
    file_handler.addFilter(job)
    root.addHandler(file_handler)
    return log_file
