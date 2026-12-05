"""Cyrillic, spaces and shell-special characters in every path (C:\\Users\\Андрій Петренко\\...):
project folder, source video, fonts folder (= install folder) and export folder. The fragile spot
is the ASS path inside the ffmpeg filter graph (`subtitles=...:fontsdir=...`)."""

import shutil
from pathlib import Path

import pytest

from streamcut_engine.media import ffmpeg as media
from streamcut_engine.projects import ProjectStore

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401
from .test_export import exp, probe, wait_export  # noqa: F401

WEIRD = "Андрій Петренко/Відео з пробілами (тест) #1 & co"
FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"


@pytest.fixture
def projects_dir(tmp_path: Path) -> Path:  # overrides conftest: comp/exp build the project here
    return tmp_path / WEIRD / "проекты"


def test_media_tools_with_unicode_paths(tmp_path, sample_video):
    import threading

    folder = tmp_path / WEIRD
    folder.mkdir(parents=True)
    src = folder / "Мой стрим — финал [1080p].mp4"
    shutil.copy(sample_video, src)
    info = media.probe(src)
    assert info.width == 320 and info.duration_s == pytest.approx(3, abs=0.2)
    wav = media.extract_audio(src, folder / "аудио.wav", info.duration_s, threading.Event())
    assert wav.is_file() and wav.stat().st_size > 1000
    jpg = media.make_frame(src, folder / "кадр.jpg", 1.0, 160, threading.Event())
    assert jpg.is_file()


def test_export_with_unicode_paths(exp, projects_dir, monkeypatch):  # noqa: F811
    c, pid, ids = exp
    root = projects_dir.parent
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    assert "Андрій" in p.dir
    video = root / "Мой стрим #1 (финал) & co.mp4"
    shutil.copy(p.paths.video, video)
    p.paths.video = str(video)
    store.save(p)
    fonts = root / "Program Files" / "StreamCut — тест" / "fonts"  # the install folder can be anywhere
    shutil.copytree(FONTS, fonts)
    monkeypatch.setenv("STREAMCUT_FONTS_DIR", str(fonts))
    out = root / "Видео" / "клипы"
    monkeypatch.setenv("STREAMCUT_EXPORT_DIR", str(out))

    assert c.post(f"/projects/{pid}/export", json={"moment_ids": ids[:1]}).status_code == 200
    job = wait_export(c, pid)["jobs"][0]
    assert job["status"] == "done", job
    file = Path(job["file"])
    assert out in file.parents and file.is_file()  # <export folder>/<project>/01_….mp4
    assert "�" not in str(file)
    streams = {s["codec_type"] for s in probe(file)["streams"]}
    assert streams == {"video", "audio"}
