"""Ollama / OpenAI-compatible clients against a fake local HTTP server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from streamcut_engine import llm
from streamcut_engine.errors import EngineError
from streamcut_engine.schemas import AppSettings

SCHEMA = {"type": "object", "properties": {"category": {"type": "string"}}, "required": ["category"]}


class Fake:
    """Records requests; `routes[path]` = (status, body) or a callable(request_json) -> (status, body)."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict, dict]] = []
        self.routes: dict = {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                fake.requests.append((self.path, body, dict(self.headers)))
                route = fake.routes.get(self.path, (404, {"error": "nope"}))
                status, out = route(body) if callable(route) else route
                data = out.encode() if isinstance(out, str) else json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _serve

            def log_message(self, *a):  # quiet
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.close()


def test_ollama_chat_sends_the_schema_and_parses_the_answer(fake):
    fake.routes["/api/chat"] = (200, {"message": {"content": '{"category": "sad"}'}})
    out = llm.OllamaClient(fake.url, "qwen2.5:7b-instruct").complete_json("sys", "user", SCHEMA)
    assert out == {"category": "sad"}
    _, body, _ = fake.requests[0]
    assert body["format"] == SCHEMA and body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_ollama_status_and_auto_resolution(fake):
    fake.routes["/api/tags"] = (200, {"models": [{"name": "qwen2.5:7b-instruct"}, {"name": "llama3.1:latest"}]})
    fake.routes["/api/version"] = (200, {"version": "0.13.0"})
    s = AppSettings(ollama_url=fake.url)
    st = llm.ollama_status(s)
    assert st.running and st.has_model and st.version == "0.13.0"
    client, status = llm.resolve(s, llm.LlmKeys())
    assert isinstance(client, llm.OllamaClient) and status.active == "ollama"
    _, status = llm.resolve(s.model_copy(update={"ollama_model": "llama3.1"}), llm.LlmKeys())  # ":latest" matches
    assert status.active == "ollama"
    _, status = llm.resolve(s.model_copy(update={"ollama_model": "mistral"}), llm.LlmKeys())
    assert status.active is None and status.reason == "ollama_no_model"


def test_no_ollama_means_rules_only():
    _, status = llm.resolve(AppSettings(ollama_url="http://127.0.0.1:9"), llm.LlmKeys())
    assert status.active is None and status.reason == "ollama_not_running"
    _, status = llm.resolve(AppSettings(llm_provider="off"), llm.LlmKeys())
    assert status.reason == "llm_off"


def test_openai_compatible_falls_back_to_json_object(fake):
    def chat(body):
        if body["response_format"]["type"] == "json_schema":
            return 400, {"error": "json_schema not supported"}
        return 200, {"choices": [{"message": {"content": '```json\n{"category": "funny"}\n```'}}]}

    fake.routes["/v1/chat/completions"] = chat
    out = llm.OpenAICompatClient(fake.url + "/v1", "local-model", "sk-test-123456").complete_json("s", "u", SCHEMA)
    assert out == {"category": "funny"}
    assert fake.requests[0][2].get("Authorization") == "Bearer sk-test-123456"
    assert len(fake.requests) == 2


def test_errors_map_to_codes(fake):
    fake.routes["/v1/chat/completions"] = (401, {"error": "bad key"})
    with pytest.raises(EngineError) as e:
        llm.OpenAICompatClient(fake.url + "/v1", "m", "k").complete_json("s", "u", SCHEMA)
    assert e.value.code == "llm_auth"
    fake.routes["/api/chat"] = (200, {"message": {"content": "I think it is sad"}})
    with pytest.raises(EngineError) as e:
        llm.OllamaClient(fake.url, "m").complete_json("s", "u", SCHEMA)
    assert e.value.code == "llm_failed"
    with pytest.raises(EngineError) as e:
        llm.OllamaClient("http://127.0.0.1:9", "m", timeout=2).complete_json("s", "u", SCHEMA)
    assert e.value.code == "network"


def test_pull_reports_progress(fake):
    lines = "\n".join(json.dumps(x) for x in (
        {"status": "pulling manifest"}, {"status": "pulling", "total": 100, "completed": 40},
        {"status": "pulling", "total": 100, "completed": 100}, {"status": "success"}))
    fake.routes["/api/pull"] = (200, lines)
    seen = []
    llm.ollama_pull(AppSettings(ollama_url=fake.url), threading.Event(), lambda d, t: seen.append((d, t)))
    assert seen == [(40, 100), (100, 100)]
    assert fake.requests[0][1] == {"model": "qwen2.5:7b-instruct", "stream": True}


def test_parse_json_object_tolerates_chatter():
    assert llm.parse_json_object('Sure! {"a": 1} hope it helps') == {"a": 1}
