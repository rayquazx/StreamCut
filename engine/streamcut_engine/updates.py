"""Version check against GitHub Releases (stable / beta channel). No auto-update: only a link."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request

from . import __version__
from .analysis.config import load_yaml
from .schemas import UpdateInfo

log = logging.getLogger(__name__)


def parse(version: str) -> tuple[int, int, int, int, int]:
    """'v2.0.0-beta.3' -> (2, 0, 0, 0, 3); a release sorts after its betas: (2, 0, 0, 1, 0)."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)(?:-(?:beta|b)\.?(\d+))?", version.strip())
    if not m:
        return (0, 0, 0, 0, 0)
    major, minor, patch, beta = m.groups()
    return (int(major), int(minor), int(patch), 0 if beta else 1, int(beta or 0))


def check(channel: str, timeout: float = 8.0) -> UpdateInfo:
    repo = str(load_yaml("app.yaml").get("release_repo") or "").strip()
    info = UpdateInfo(current=__version__, configured=bool(repo))
    if not repo:
        return info
    if os.environ.get("STREAMCUT_OFFLINE"):
        info.error = "offline"
        return info
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases?per_page=20",
                                     headers={"User-Agent": "StreamCut", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
            releases = json.load(resp)
    except Exception as exc:  # noqa: BLE001 - offline / rate limit: report, do not fail
        info.error = str(exc)[:200]
        return info
    candidates = [r for r in releases if not r.get("draft") and (channel == "beta" or not r.get("prerelease"))]
    if not candidates:
        return info
    best = max(candidates, key=lambda r: parse(r.get("tag_name", "")))
    info.latest = best.get("tag_name", "").lstrip("v")
    info.url = best.get("html_url")
    info.has_update = parse(best.get("tag_name", "")) > parse(__version__)
    return info
