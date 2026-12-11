import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from streamcut_engine.main import create_app
from streamcut_engine.media.tools import NO_WINDOW, find_tool

TOKEN = "test-token"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolated_user_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Tests never touch the real settings.json, export folder or global pause state."""
    from streamcut_engine.resources import governor

    monkeypatch.setenv("STREAMCUT_SETTINGS_FILE", str(tmp_path / "user" / "settings.json"))
    monkeypatch.setenv("STREAMCUT_EXPORT_DIR", str(tmp_path / "exports"))
    monkeypatch.setenv("STREAMCUT_OFFLINE", "1")  # no update checks from tests
    monkeypatch.setenv("STREAMCUT_LLM", "off")  # never the real local Ollama
    monkeypatch.setenv("STREAMCUT_PROFILES_DIR", str(tmp_path / "user" / "profiles"))
    monkeypatch.setenv("STREAMCUT_ANALYSIS_CACHE_DIR", str(tmp_path / "user" / "analysis-cache"))
    monkeypatch.setenv("STREAMCUT_CHANNELS_FILE", str(tmp_path / "user" / "channels.json"))
    monkeypatch.setenv("STREAMCUT_LIBRARY_DB", str(tmp_path / "user" / "library.db"))
    monkeypatch.setenv("STREAMCUT_TEMPLATES_DIR", str(tmp_path / "user" / "templates"))
    monkeypatch.setenv("STREAMCUT_COMPILATIONS_FILE", str(tmp_path / "user" / "compilations.json"))
    yield
    from streamcut_engine import cache

    governor.resume()
    governor.configure(100, None, "normal")
    cache.configure(None)


@pytest.fixture
def projects_dir(tmp_path: Path) -> Path:
    return tmp_path / "projects"


@pytest.fixture
def client(projects_dir: Path):
    app = create_app(token=TOKEN, projects_dir=projects_dir)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c:
        yield c


def _generate(path: Path, args: list[str]) -> Path:
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not installed")
    if not path.is_file():
        FIXTURES.mkdir(exist_ok=True)
        subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args, str(path)],
            check=True,
            creationflags=NO_WINDOW,
        )
    return path


@pytest.fixture(scope="session")
def sample_video() -> Path:
    """3 s 320x240@30 H.264 + 44.1 kHz stereo AAC sine. Generated, never committed."""
    return _generate(
        FIXTURES / "sample_320x240_30fps.mp4",
        [
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
            "-t", "3", "-ac", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        ],
    )


@pytest.fixture(scope="session")
def silent_video() -> Path:
    """2 s video without an audio track."""
    return _generate(
        FIXTURES / "silent_160x120.mkv",
        ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=25", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p"],
    )
