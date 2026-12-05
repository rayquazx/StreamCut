"""Multilingual sentiment (RU/EN): distilbert-multilingual student, int8 ONNX (~136 MB)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

import numpy as np

MAX_TOKENS = 128
BATCH = 16


class SentimentModel(Protocol):
    def predict(self, texts: list[str]) -> list[dict[str, float]]:
        """Per text: {"positive": p, "neutral": p, "negative": p}."""
        ...


class OnnxSentiment:
    def __init__(self, model_dir: Path, threads: int = 4) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding()
        config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        id2label = config.get("id2label", {})
        self.labels = [str(id2label.get(str(i), id2label.get(i, i))).lower() for i in range(len(id2label))]
        opts = ort.SessionOptions()
        from ..resources import governor

        opts.intra_op_num_threads = min(threads, governor.threads()) if governor.limited() else threads
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_dir / "model_int8.onnx"), opts, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def predict(self, texts: list[str]) -> list[dict[str, float]]:
        out: list[dict[str, float]] = []
        for i in range(0, len(texts), BATCH):
            batch = [t or "." for t in texts[i : i + BATCH]]
            enc = self.tokenizer.encode_batch(batch)
            feed = {
                "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
            }
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
            logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            probs = np.exp(logits - logits.max(axis=1, keepdims=True))
            probs /= probs.sum(axis=1, keepdims=True)
            out += [{label: round(float(p), 4) for label, p in zip(self.labels, row)} for row in probs]
        return out
