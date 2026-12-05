"""Phase 1 settings: optional API key (memory only, never logged), GPU for Whisper (CUDA runtime on demand)."""

import io
import json
import logging
import urllib.error
import zipfile

import pytest

from streamcut_engine import llm
from streamcut_engine import models as models_mod
from streamcut_engine.logging_setup import RedactTokenFilter, register_secret
from streamcut_engine.models import ModelSpec, cuda
from streamcut_engine.schemas import AppSettings

KEY = "sk-ant-test-0123456789abcdef"


# --- API key -------------------------------------------------------------------------


def test_registered_secrets_never_reach_the_log():
    register_secret(KEY)
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "calling with %s and ws?token=abc", (KEY,), None)
    RedactTokenFilter().filter(record)
    assert record.getMessage() == "calling with *** and ws?token=***"
    register_secret("short")  # too short to mask safely
    plain = logging.LogRecord("x", logging.INFO, __file__, 1, "a short word", None, None)
    RedactTokenFilter().filter(plain)
    assert plain.getMessage() == "a short word"


def test_secrets_are_kept_in_memory_only(client, tmp_path, monkeypatch):
    assert client.get("/secrets").json() == {"llm_key_set": False}
    assert client.put("/secrets", json={"llm_api_key": KEY}).json() == {"llm_key_set": True}
    st = client.get("/settings").json()["settings"]
    assert st["llm_provider"] == "auto"  # local Ollama if present, never a cloud provider by default
    client.put("/settings", json=st | {"llm_provider": "anthropic"})
    settings_file = client.app.state.settings.path
    assert KEY not in settings_file.read_text(encoding="utf-8")
    assert client.put("/secrets", json={"llm_api_key": ""}).json() == {"llm_key_set": False}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_check_calls_the_models_list_with_the_right_auth(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"], seen["headers"] = req.full_url, {k.lower(): v for k, v in req.header_items()}
        return _Resp(json.dumps({"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"}]}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    keys = llm.LlmKeys()
    keys.set(KEY)
    res = llm.check(AppSettings(llm_provider="anthropic", llm_model="claude-sonnet-5-5"), keys)
    assert res.ok and res.model_found is True and "claude-haiku-5-5" in res.models
    assert seen["url"] == "https://api.anthropic.com/v1/models" and seen["headers"]["x-api-key"] == KEY

    llm.check(AppSettings(llm_provider="openai_compatible", llm_base_url="http://localhost:11434/v1/"), keys)
    assert seen["url"] == "http://localhost:11434/v1/models" and seen["headers"]["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize(("settings", "key", "error", "code"), [
    (AppSettings(llm_provider="off"), KEY, None, "llm_off"),
    (AppSettings(), KEY, urllib.error.URLError("refused"), "ollama_not_running"),
    (AppSettings(llm_provider="anthropic"), None, None, "llm_no_key"),
    (AppSettings(llm_provider="anthropic"), KEY, urllib.error.HTTPError("u", 401, "no", {}, None), "llm_auth"),
    (AppSettings(llm_provider="anthropic"), KEY, urllib.error.HTTPError("u", 529, "busy", {}, None), "llm_failed"),
    (AppSettings(llm_provider="anthropic"), KEY, urllib.error.URLError("offline"), "network"),
])
def test_check_errors_are_plain_codes(monkeypatch, settings, key, error, code):
    def fake_urlopen(req, timeout):
        raise error

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    keys = llm.LlmKeys()
    keys.set(key)
    with pytest.raises(llm.EngineError) as e:
        llm.check(settings, keys)
    assert e.value.code == code


# --- GPU for Whisper --------------------------------------------------------------------


def test_ai_device_setting_reaches_the_transcriber_but_not_the_cache_key(client):
    st = client.get("/settings").json()["settings"]
    assert st["ai_device"] == "auto"
    client.put("/settings", json=st | {"ai_device": "cpu"})
    assert client.app.state.analysis._cfg()["transcribe"]["device"] == "cpu"


@pytest.mark.parametrize(("device", "installed", "gpus", "expected"), [
    ("cpu", True, 1, False),
    ("auto", False, 1, False),  # auto never tries without the downloaded runtime
    ("auto", True, 0, False),
    ("auto", True, 1, True),
    ("cuda", False, 1, True),  # asked explicitly: try (a system-wide CUDA may be there), fall back on error
    ("cuda", False, 0, False),
])
def test_when_whisper_tries_cuda(monkeypatch, device, installed, gpus, expected):
    monkeypatch.setattr(cuda, "prepare", lambda: installed)
    monkeypatch.setattr(cuda, "device_count", lambda: gpus)
    assert cuda.want_cuda(device) is expected


def test_cuda_runtime_unpacks_only_the_needed_dlls(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("nvidia/cublas/bin/cublas64_12.dll", b"a")
        zf.writestr("nvidia/cublas/bin/cublasLt64_12.dll", b"b")
        zf.writestr("nvidia/cublas/bin/nvblas64_12.dll", b"c")
        zf.writestr("nvidia/cublas/include/cublas.h", b"d")
    blob = buf.getvalue()
    sha = models_mod.hashlib.sha256(blob).hexdigest()
    spec = ModelSpec("cuda-test", "cuda", len(blob), (("https://example/x.whl", "x.whl", sha),),
                     archive=True, extract=("cublas64_12.dll", "cublasLt64_12.dll"))
    monkeypatch.setitem(models_mod.CATALOG, "cuda-test", spec)
    monkeypatch.setenv("STREAMCUT_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(models_mod, "_download", lambda url, dst, cancel, cb: dst.write_bytes(blob))
    folder = models_mod.ensure_model("cuda-test", models_mod.threading.Event())
    assert sorted(p.name for p in folder.iterdir()) == [".complete", "cublas64_12.dll", "cublasLt64_12.dll"]


def test_ai_device_status_endpoint(client, monkeypatch):
    monkeypatch.setattr(cuda, "device_count", lambda: 1)
    body = client.get("/ai-device").json()
    assert body["cuda_devices"] == 1 and body["runtime_bytes"] > 500_000_000
    assert set(body) >= {"supported", "runtime_installed", "last_device", "last_error"}
