import pytest
from fastapi.testclient import TestClient

from streamcut_engine.main import create_app

TOKEN = "test-token"


@pytest.fixture
def client():
    with TestClient(create_app(token=TOKEN), headers={"X-Engine-Token": TOKEN}) as c:
        yield c
