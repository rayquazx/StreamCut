"""The committed contract in shared/ must match the engine code."""

import json
from pathlib import Path

from streamcut_engine.export_openapi import build_openapi

SHARED = Path(__file__).resolve().parents[2] / "shared" / "openapi.json"


def test_shared_openapi_is_up_to_date():
    assert SHARED.exists(), "shared/openapi.json missing - run `npm run contract`"
    committed = json.loads(SHARED.read_text(encoding="utf-8"))
    assert committed == build_openapi(), "API changed - run `npm run contract` and commit shared/"


def test_ws_messages_are_in_contract():
    schemas = build_openapi()["components"]["schemas"]
    assert {"WsHello", "WsTaskUpdate", "TaskInfo"} <= schemas.keys()
