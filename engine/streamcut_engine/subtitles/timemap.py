"""Source seconds <-> output seconds of a clip with removed parts (cuts)."""

from __future__ import annotations

from dataclasses import dataclass

from ..schemas import TimeRange

MIN_SEGMENT_S = 0.1


@dataclass(frozen=True)
class TimeMap:
    segments: tuple[tuple[float, float], ...]  # kept parts, source seconds, sorted

    @classmethod
    def build(cls, start: float, end: float, cuts: list[TimeRange] | None = None) -> TimeMap:
        kept: list[tuple[float, float]] = [(start, end)]
        for cut in sorted(cuts or [], key=lambda c: c.start):
            a, b = max(cut.start, start), min(cut.end, end)
            if b <= a:
                continue
            nxt: list[tuple[float, float]] = []
            for s, e in kept:
                if b <= s or a >= e:
                    nxt.append((s, e))
                    continue
                if a > s:
                    nxt.append((s, a))
                if b < e:
                    nxt.append((b, e))
            kept = nxt
        kept = [(s, e) for s, e in kept if e - s >= MIN_SEGMENT_S]
        if not kept:  # never cut everything away
            kept = [(start, min(end, start + max(MIN_SEGMENT_S, end - start)))]
        return cls(tuple(kept))

    @property
    def start(self) -> float:
        return self.segments[0][0]

    @property
    def duration(self) -> float:
        return sum(e - s for s, e in self.segments)

    @property
    def has_cuts(self) -> bool:
        return len(self.segments) > 1

    def to_out(self, t: float) -> float:
        """Output time of a source moment; inside a cut -> the cut point."""
        acc = 0.0
        for s, e in self.segments:
            if t < s:
                return acc
            if t <= e:
                return acc + (t - s)
            acc += e - s
        return acc

    def to_src(self, t: float) -> float:
        acc = 0.0
        for s, e in self.segments:
            if t <= acc + (e - s):
                return s + max(t - acc, 0.0)
            acc += e - s
        return self.segments[-1][1]

    def visible(self, a: float, b: float) -> list[tuple[float, float]]:
        """Output intervals of the source interval [a, b] (several if a cut is inside)."""
        out = []
        for s, e in self.segments:
            lo, hi = max(a, s), min(b, e)
            if hi > lo:
                out.append((self.to_out(lo), self.to_out(hi)))
        return out

    def relative(self, clip_start: float) -> list[tuple[float, float]]:
        """Kept parts relative to the clip start (for ffmpeg trim after input seeking)."""
        return [(s - clip_start, e - clip_start) for s, e in self.segments]
