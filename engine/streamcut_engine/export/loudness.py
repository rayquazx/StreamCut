"""Two-pass loudness normalisation to -14 LUFS (EBU R128 via ffmpeg loudnorm).

Pass 1 measures the clip's own audio (after cuts) quickly, audio only; pass 2 (inside the
export graph) applies loudnorm with the measured values in linear mode, so the result lands
on target without pumping.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
from typing import Any

from ..composition.render import RenderSpec, music_input_args, music_parts
from ..errors import EngineError
from ..media.ffmpeg import Cancelled
from ..media.tools import NO_WINDOW, require_tool
from ..resources import governor


def _audio_graph(spec: RenderSpec, tail: str) -> str:
    """The clip's final audio (after cuts, with the music mixed in, as in the export) -> tail -> [a]."""
    parts: list[str] = []
    voice: str | None = None
    if spec.has_audio and spec.has_cuts and spec.segments:
        n = len(spec.segments)
        parts.append(f"[0:a]asplit={n}" + "".join(f"[s{i}]" for i in range(n)))
        for i, (a, b) in enumerate(spec.segments):
            parts.append(f"[s{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[c{i}]")
        parts.append("".join(f"[c{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[cat]")
        voice = "cat"
    elif spec.has_audio:
        voice = "0:a"
    mparts, label = music_parts(spec, voice, 1)
    parts.extend(mparts)
    parts.append(f"[{label}]{tail}[a]")
    return ";".join(parts)


def measure(spec: RenderSpec, target: dict[str, float], cancel: threading.Event) -> dict[str, Any]:
    """loudnorm pass 1: input_i / input_tp / input_lra / input_thresh / target_offset."""
    i, tp, lra = target["integrated"], target["true_peak"], target["lra"]
    src_dur = spec.segments[-1][1] if spec.has_cuts and spec.segments else spec.end - spec.start
    graph = _audio_graph(spec, f"loudnorm=I={i}:TP={tp}:LRA={lra}:print_format=json")
    cmd = [require_tool("ffmpeg"), "-nostdin", "-hide_banner", "-nostats", "-ss", f"{spec.start:.3f}", "-t", f"{src_dur:.3f}",
           "-i", str(spec.video), *music_input_args(spec), "-filter_complex", graph, "-map", "[a]", "-vn", "-f", "null", "-"]
    governor.wait_if_paused(cancel)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", creationflags=NO_WINDOW)
    governor.register(proc)

    def watch() -> None:
        while proc.poll() is None:
            if cancel.wait(0.2):
                proc.kill()
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        _, err = proc.communicate()
    finally:
        governor.unregister(proc)
    if cancel.is_set():
        raise Cancelled()
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", err or "", re.S)
    if proc.returncode != 0 or not m:
        raise EngineError("ffmpeg_failed", f"Loudness measurement failed: {(err or '')[-400:]}", 500)
    data = json.loads(m.group(0))
    return {k: float(v) for k, v in data.items() if k.startswith(("input_", "target_offset"))}


def second_pass_filter(measured: dict[str, Any], target: dict[str, float]) -> str:
    i, tp, lra = target["integrated"], target["true_peak"], target["lra"]
    mi = measured["input_i"]
    if mi == float("-inf") or mi < -70:  # silence: nothing to normalise
        return "aresample=48000"
    return (
        f"loudnorm=I={i}:TP={tp}:LRA={lra}:measured_I={mi:.2f}:measured_TP={measured['input_tp']:.2f}:"
        f"measured_LRA={measured['input_lra']:.2f}:measured_thresh={measured['input_thresh']:.2f}:"
        f"offset={measured['target_offset']:.2f}:linear=true:print_format=summary,aresample=48000"
    )
