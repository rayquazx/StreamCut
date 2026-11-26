"""Safe zones (platform buttons/captions) and overlay checks."""

from __future__ import annotations

from typing import Any

from ..analysis.config import load_yaml
from ..schemas import OverlayBox, SafePlatform, SafeZone, SafeZonesConfig, SafeZoneWarning

SIDES = ("top", "bottom", "right")


def load_config() -> dict[str, Any]:
    return load_yaml("safezones.yaml")


def config_view() -> SafeZonesConfig:
    cfg = load_config()
    ref = cfg["reference"]
    return SafeZonesConfig(reference_width=ref["width"], reference_height=ref["height"], platforms=cfg["platforms"])


def zones_px(platform: SafePlatform, out_w: int, out_h: int, cfg: dict[str, Any] | None = None) -> tuple[list[SafeZone], bool]:
    """Zones in output pixels; scaled from the 9:16 reference (approximate for other aspects)."""
    cfg = cfg or load_config()
    ref = cfg["reference"]
    p = cfg["platforms"][platform.value]
    sy, sx = out_h / ref["height"], out_w / ref["width"]
    zones = [
        SafeZone(side="top", px=int(round(p["top"] * sy))),
        SafeZone(side="bottom", px=int(round(p["bottom"] * sy))),
        SafeZone(side="right", px=int(round(p["right"] * sx))),
    ]
    approximate = abs(out_w / out_h - ref["width"] / ref["height"]) > 0.01
    return zones, approximate


def box_px(box: OverlayBox, out_w: int, out_h: int, aspect: float | None = None) -> tuple[float, float, float, float]:
    """(x1, y1, x2, y2) in output pixels. h == 0 -> height from the asset aspect (w / h)."""
    x1, y1 = box.x / 100 * out_w, box.y / 100 * out_h
    w = box.w / 100 * out_w
    h = box.h / 100 * out_h if box.h > 0 else (w / aspect if aspect else w / 4)
    return x1, y1, x1 + w, y1 + h


def check(
    overlays: dict[str, tuple[OverlayBox | None, float | None]],
    platform: SafePlatform,
    out_w: int,
    out_h: int,
) -> list[SafeZoneWarning]:
    """overlays: name -> (box, asset aspect). Returns one warning per (overlay, side) intersection."""
    zones, _ = zones_px(platform, out_w, out_h)
    size = {z.side: z.px for z in zones}
    warnings: list[SafeZoneWarning] = []
    for name, (box, aspect) in overlays.items():
        if box is None or not box.enabled:
            continue
        x1, y1, x2, y2 = box_px(box, out_w, out_h, aspect)
        hits = {
            "top": y1 < size["top"],
            "bottom": y2 > out_h - size["bottom"],
            "right": x2 > out_w - size["right"] and y2 > size["top"] and y1 < out_h - size["bottom"],
        }
        warnings += [SafeZoneWarning(overlay=name, side=side, platform=platform) for side in SIDES if hits[side]]
    return warnings
