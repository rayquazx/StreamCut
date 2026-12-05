"""Optional LLM provider (off by default): the user's own API key, kept in memory only.

Electron stores the key encrypted (safeStorage / DPAPI) and hands it over with PUT /secrets after each
engine start; it is never written to settings.json or the logs (logging_setup.register_secret).
Nothing in the pipeline calls the provider yet: `check()` only verifies that the key works.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from .errors import EngineError
from .logging_setup import register_secret
from .schemas import AppSettings, LlmCheckResult

log = logging.getLogger(__name__)

ANTHROPIC_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
OPENAI_URL = "https://api.openai.com/v1"
TIMEOUT_S = 15


class LlmKeys:
    def __init__(self) -> None:
        self._key: str | None = None

    @property
    def is_set(self) -> bool:
        return bool(self._key)

    def set(self, key: str | None) -> None:
        key = (key or "").strip() or None
        if key:
            register_secret(key)
        self._key = key

    def get(self) -> str | None:
        return self._key


def models_request(settings: AppSettings, key: str) -> urllib.request.Request:
    """A free, read-only call (list models) that fails with 401 on a wrong key; no tokens are spent."""
    if settings.llm_provider == "anthropic":
        base = (settings.llm_base_url or ANTHROPIC_URL).rstrip("/")
        headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    else:
        base = (settings.llm_base_url or OPENAI_URL).rstrip("/")
        headers = {"Authorization": f"Bearer {key}"}
    return urllib.request.Request(f"{base}/models", headers={**headers, "User-Agent": "StreamCut"})


def check(settings: AppSettings, keys: LlmKeys) -> LlmCheckResult:
    """Blocking: call through run_in_thread."""
    if settings.llm_provider == "off":
        raise EngineError("llm_off", "Choose an AI provider first", 400)
    key = keys.get()
    if not key:
        raise EngineError("llm_no_key", "No API key saved", 400)
    req = models_request(settings, key)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as res:  # noqa: S310 - https URL from settings
            body = json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        log.warning("llm check failed: HTTP %s", exc.code)
        if exc.code in (401, 403):
            raise EngineError("llm_auth", "The provider rejected the API key", 400) from None
        raise EngineError("llm_failed", f"The provider answered HTTP {exc.code}", 502, params={"status": exc.code}) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("llm check failed: %s", exc)
        raise EngineError("network", "Cannot reach the AI provider", 502) from None
    except ValueError:
        body = {}
    models = [m.get("id") for m in body.get("data", []) if isinstance(m, dict) and m.get("id")]
    return LlmCheckResult(ok=True, models=models[:50],
                          model_found=None if not settings.llm_model else settings.llm_model in models)
