import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from streamcut_engine import __version__
from streamcut_engine.main import create_app

from .conftest import TOKEN


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__


def test_rejects_missing_token():
    with TestClient(create_app(token=TOKEN)) as c:
        r = c.get("/health")
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


def test_ws_rejects_bad_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=wrong") as ws:
            ws.receive_text()


def test_cors_allows_dev_and_packaged_origins(client):
    for origin in ("http://localhost:5173", "null"):
        r = client.options(
            "/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert r.headers.get("access-control-allow-origin") == origin
    r = client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers


def _next_task_msg(ws, task_id):
    while True:
        msg = json.loads(ws.receive_text())
        if msg["type"] == "task" and msg["task"]["id"] == task_id:
            return msg["task"]


def test_demo_task_streams_progress_to_done(client):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "hello"
        assert hello["version"] == __version__

        task = client.post("/tasks/demo", json={"duration_s": 0.2, "steps": 4}).json()
        progress = []
        while True:
            t = _next_task_msg(ws, task["id"])
            progress.append(t["progress"])
            if t["status"] in ("done", "failed", "cancelled"):
                break
        assert t["status"] == "done"
        assert t["progress"] == 1.0
        assert progress == sorted(progress)
        assert 0.5 in progress  # intermediate updates were streamed


def test_demo_task_can_be_cancelled(client):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()  # hello
        task = client.post("/tasks/demo", json={"duration_s": 30, "steps": 300}).json()
        while _next_task_msg(ws, task["id"])["status"] != "running":
            pass
        assert client.post(f"/tasks/{task['id']}/cancel").status_code == 200
        while True:
            t = _next_task_msg(ws, task["id"])
            if t["status"] != "running":
                break
        assert t["status"] == "cancelled"
        assert t["progress"] < 1.0


def test_cancel_unknown_task(client):
    r = client.post("/tasks/nope/cancel")
    assert r.status_code == 404
    assert r.json()["code"] == "task_not_found"


def test_validation_rejects_bad_demo_request(client):
    assert client.post("/tasks/demo", json={"duration_s": -1}).status_code == 422
