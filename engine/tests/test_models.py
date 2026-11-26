"""Real models (download on first run). Opt-in: npm run test:engine -- -m model"""

import threading

import numpy as np
import pytest

from streamcut_engine.models import ensure_model, is_installed, model_path

from .analysis_fakes import tone

pytestmark = pytest.mark.model


def test_yamnet_download_and_classify():
    from streamcut_engine.analysis.yamnet import YamNet

    folder = ensure_model("yamnet", threading.Event())
    assert is_installed("yamnet")
    y = YamNet(folder / "yamnet.onnx", folder / "labels.txt")
    scores = y.scores_per_second(np.zeros(16000 * 3, dtype=np.float32)).mean(axis=0)
    assert y.labels[int(np.argmax(scores))] == "Silence"
    assert len(y.class_indices(["Laughter", "Screaming", "Applause", "Crying, sobbing"])) == 4


def test_sentiment_ru_en():
    from streamcut_engine.analysis.sentiment import OnnxSentiment

    model = OnnxSentiment(ensure_model("sentiment", threading.Event()))
    preds = model.predict([
        "Это просто ужасно, я ненавижу эту игру",
        "Как же круто, это лучший момент!",
        "I hate this, it's terrible",
        "This is amazing, I love it",
    ])
    assert preds[0]["negative"] > preds[0]["positive"]
    assert preds[1]["positive"] > preds[1]["negative"]
    assert preds[2]["negative"] > preds[2]["positive"]
    assert preds[3]["positive"] > preds[3]["negative"]


def test_whisper_small_loads_and_runs():
    from streamcut_engine.analysis.transcribe import WhisperTranscriber

    ensure_model("whisper-small", threading.Event())
    tr = WhisperTranscriber(model_path("whisper-small"), {"device": "cpu", "compute_type": "int8", "cpu_threads": 4})
    segments = tr.transcribe(tone(3, amp=0.01), "ru", threading.Event(), lambda t: None)
    assert isinstance(segments, list)  # a quiet tone: no crash, (almost) no speech


def test_yunet_download_and_detect():
    from streamcut_engine.composition.faces import YuNet

    folder = ensure_model("yunet", threading.Event())
    det = YuNet(folder / "yunet.onnx")
    assert det.detect(np.zeros((360, 640, 3), dtype=np.uint8)) == []  # no faces in a black frame
