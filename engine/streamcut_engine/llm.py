"""LLM providers for the moment classifier.

- Ollama (free, local; the default through llm_provider=auto): native /api/chat with a JSON schema
- OpenAI-compatible: /chat/completions with response_format json_schema (LM Studio, OpenAI, Gemini...)
- Anthropic: the key check only (Phase 1); not used for classification

A cloud key is the user's own, kept in memory only: Electron stores it encrypted (safeStorage / DPAPI)
and hands it over with PUT /secrets after each engine start; it is never written to settings.json or
the logs (logging_setup.register_secret). stdlib urllib only.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from .errors import EngineError
from .logging_setup import register_secret
from collections.abc import Callable
from typing import Any, Protocol

from .schemas import AppSettings, LlmCheckResult, LlmStatus, OllamaStatus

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
    if settings.llm_provider in ("auto", "ollama"):
        st = ollama_status(settings)
        if not st.running:
            raise EngineError("ollama_not_running", "Ollama is not running", 400)
        return LlmCheckResult(ok=True, models=st.models[:50], model_found=st.has_model)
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


# --- classification clients -------------------------------------------------------

CHAT_TIMEOUT_S = 120


class JsonClient(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        """One chat turn constrained to `schema`; returns the parsed JSON object."""
        ...


def _post_json(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "StreamCut", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 - URL from settings
            return json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace") if exc.fp else ""
        log.warning("llm call failed: HTTP %s %s", exc.code, detail)
        if exc.code in (401, 403):
            raise EngineError("llm_auth", "The provider rejected the API key", 400) from None
        raise EngineError("llm_failed", f"The AI answered HTTP {exc.code}", 502, params={"status": exc.code}) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("llm call failed: %s", exc)
        raise EngineError("network", "Cannot reach the AI", 502) from None
    except ValueError as exc:
        raise EngineError("llm_failed", f"The AI sent invalid JSON: {exc}", 502) from None


def parse_json_object(text: str) -> dict[str, Any]:
    """The model's answer as a JSON object; tolerates ```json fences and text around the object."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(text)
    except ValueError:
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            raise EngineError("llm_failed", "The AI did not answer with JSON", 502) from None
        try:
            data = json.loads(text[a : b + 1])
        except ValueError:
            raise EngineError("llm_failed", "The AI did not answer with JSON", 502) from None
    if not isinstance(data, dict):
        raise EngineError("llm_failed", "The AI did not answer with a JSON object", 502)
    return data


class OllamaClient:
    name = "ollama"

    def __init__(self, url: str, model: str, timeout: float = CHAT_TIMEOUT_S, num_ctx: int = 8192) -> None:
        self.url, self.model, self.timeout, self.num_ctx = url.rstrip("/"), model, timeout, num_ctx

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.model, "stream": False, "format": schema, "keep_alive": "10m",
            "options": {"temperature": 0.2, "num_ctx": self.num_ctx},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        res = _post_json(f"{self.url}/api/chat", body, {}, self.timeout)
        return parse_json_object(str((res.get("message") or {}).get("content") or ""))


class OpenAICompatClient:
    name = "openai_compatible"

    def __init__(self, base_url: str, model: str, key: str | None, timeout: float = CHAT_TIMEOUT_S) -> None:
        self.base, self.model, self.key, self.timeout = base_url.rstrip("/"), model, key, timeout

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        body: dict[str, Any] = {
            "model": self.model, "temperature": 0.2,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "moment", "schema": schema, "strict": True}},
        }
        try:
            res = _post_json(f"{self.base}/chat/completions", body, headers, self.timeout)
        except EngineError as exc:  # older local servers know only json_object
            if exc.code != "llm_failed" or (exc.params or {}).get("status") != 400:
                raise
            body["response_format"] = {"type": "json_object"}
            res = _post_json(f"{self.base}/chat/completions", body, headers, self.timeout)
        choices = res.get("choices") or [{}]
        return parse_json_object(str(((choices[0] or {}).get("message") or {}).get("content") or ""))


# --- Ollama status / pull -------------------------------------------------------------


def _get_json(url: str, timeout: float) -> dict[str, Any]:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "StreamCut"}),  # noqa: S310
                                timeout=timeout) as res:
        return json.loads(res.read() or b"{}")


def _same_model(a: str, b: str) -> bool:
    norm = lambda m: m if ":" in m else f"{m}:latest"  # noqa: E731 - "qwen2.5" == "qwen2.5:latest"
    return norm(a) == norm(b)


def ollama_status(settings: AppSettings, timeout: float = 2.0) -> OllamaStatus:
    base = settings.ollama_url.rstrip("/")
    try:
        tags = _get_json(f"{base}/api/tags", timeout)
        version = _get_json(f"{base}/api/version", timeout).get("version")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return OllamaStatus(running=False, model=settings.ollama_model, has_model=False)
    models = [str(m.get("name")) for m in tags.get("models", []) if isinstance(m, dict) and m.get("name")]
    return OllamaStatus(running=True, version=version, models=models, model=settings.ollama_model,
                        has_model=any(_same_model(m, settings.ollama_model) for m in models))


def resolve(settings: AppSettings, keys: LlmKeys, status: OllamaStatus | None = None
            ) -> tuple[JsonClient | None, LlmStatus]:
    """The classifier client for the current settings (None = rules only) and why."""
    st = status or (ollama_status(settings) if settings.llm_provider in ("auto", "ollama") else
                    OllamaStatus(running=False, model=settings.ollama_model, has_model=False))
    provider = settings.llm_provider
    client: JsonClient | None = None
    reason: str | None = None
    if provider in ("auto", "ollama"):
        if not st.running:
            reason = "ollama_not_running"
        elif not st.has_model:
            reason = "ollama_no_model"
        else:
            client = OllamaClient(settings.ollama_url, settings.ollama_model)
    elif provider == "openai_compatible":
        if not settings.llm_model:
            reason = "llm_no_model"
        else:
            client = OpenAICompatClient(settings.llm_base_url or OPENAI_URL, settings.llm_model, keys.get())
    elif provider == "anthropic":
        reason = "llm_provider_unsupported"
    else:
        reason = "llm_off"
    active = client.name if client else None
    return client, LlmStatus(provider=provider, active=active, reason=reason, ollama=st)  # type: ignore[arg-type]


def ollama_pull(settings: AppSettings, cancel: Any, on_progress: Callable[[int, int | None], None]) -> None:
    """Blocking: download settings.ollama_model through the Ollama server (NDJSON progress)."""
    body = json.dumps({"model": settings.ollama_model, "stream": True}).encode()
    req = urllib.request.Request(f"{settings.ollama_url.rstrip('/')}/api/pull", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "StreamCut"})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:  # noqa: S310
            for line in res:
                if cancel.is_set():
                    raise InterruptedError("pull cancelled")
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("error"):
                    raise EngineError("llm_failed", f"Ollama: {msg['error']}", 502)
                if msg.get("total"):
                    on_progress(int(msg.get("completed") or 0), int(msg["total"]))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if isinstance(exc, InterruptedError):
            raise
        raise EngineError("ollama_not_running", f"Ollama is not reachable: {exc}", 502) from None
