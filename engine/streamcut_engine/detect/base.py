"""The detector interface: swap how moments are found without touching the pipeline."""

from __future__ import annotations

from typing import Any, Protocol

from ..errors import EngineError
from .scoring import Draft, build_moments


class Detector(Protocol):
    def build(self, timeline: dict[str, Any], transcript: dict[str, Any], has_chat: bool,
              cfg: dict[str, Any]) -> list[Draft]:
        """Clip candidates (best first) from the per-second timeline and the word-timed transcript."""
        ...


class HeuristicDetector:
    """Weighted signals -> category scores -> peaks -> pause-snapped clips (detect/scoring.py)."""

    def build(self, timeline: dict[str, Any], transcript: dict[str, Any], has_chat: bool,
              cfg: dict[str, Any]) -> list[Draft]:
        return build_moments(timeline, transcript, has_chat, cfg)


DETECTORS: dict[str, Detector] = {"heuristic": HeuristicDetector()}


def get_detector(name: str | None) -> Detector:
    detector = DETECTORS.get(name or "heuristic")
    if detector is None:
        raise EngineError("invalid_config", f"Unknown detector '{name}' in scoring.yaml", 500,
                          params={"detector": str(name)})
    return detector
