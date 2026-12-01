"""Background music: mixes a music track onto a rendered highlight without re-encoding the video.

All times here are on the *output* timeline (the finished highlight), never on the sources.
"""
from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from ..core import ffmpeg

MODES = ("replace", "mix", "duck")  # music only / music + original / music ducked under original
DEFAULT_FADE = 0.3
_EPS = 1e-6
_FADE_IN = 1.0  # whole-track fade at the very start and end of the highlight
_FADE_OUT = 2.0


@dataclass(frozen=True, slots=True)
class VolumeRange:
    """Music volume ``volume`` (0..1, replaces the overall volume) between ``start`` and ``end`` seconds.
    ``fade`` is how long the change into and out of the range takes."""

    start: float
    end: float
    volume: float
    fade: float = DEFAULT_FADE


@dataclass(frozen=True, slots=True)
class MusicSettings:
    mode: str = "duck"
    volume: float = 0.3  # overall music volume (0..1) outside of any range
    ranges: tuple[VolumeRange, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MusicSettings":
        return cls(
            mode=data.get("mode", "duck"),
            volume=float(data.get("volume", 0.3)),
            ranges=tuple(VolumeRange(**r) for r in data.get("ranges", [])),
        )

    def validate(self, duration: float) -> "MusicSettings":
        """Raise ``ValueError`` (Korean message) on bad input; returns the ranges sorted by start."""
        if self.mode not in MODES:
            raise ValueError(f"알 수 없는 믹스 방식입니다: {self.mode}")
        if not 0 <= self.volume <= 1:
            raise ValueError("음악 볼륨은 0~100% 사이여야 합니다")
        ranges = tuple(sorted(self.ranges, key=lambda r: r.start))
        for r in ranges:
            if not 0 <= r.volume <= 1:
                raise ValueError("구간 볼륨은 0~100% 사이여야 합니다")
            if r.fade < 0:
                raise ValueError("구간 페이드 길이는 0초 이상이어야 합니다")
            if r.start < 0 or r.end <= r.start:
                raise ValueError("구간의 끝은 시작보다 뒤여야 합니다")
            if r.end > duration + 0.05:
                raise ValueError("구간이 완성본 길이를 벗어났습니다")
        for a, b in zip(ranges, ranges[1:]):
            if b.start < a.end - _EPS:
                raise ValueError("음악 볼륨 구간끼리 겹칠 수 없습니다")
        return replace(self, ranges=ranges)

    def fitted(self, duration: float) -> tuple["MusicSettings", bool]:
        """Ranges cut to a (new) highlight length; the flag is True when anything had to change."""
        kept: list[VolumeRange] = []
        for r in self.ranges:
            if r.start >= duration - 0.05:
                continue
            kept.append(replace(r, end=min(r.end, duration)))
        changed = tuple(kept) != self.ranges
        return replace(self, ranges=tuple(kept)), changed


def envelope(settings: MusicSettings, duration: float) -> list[tuple[float, float]]:
    """Music gain as ``(time, gain)`` points, linear in between and flat before the first / after the last.

    Every change of level (into a range, out of it, or straight from one range into the next) is a ramp
    of the range's ``fade`` centred on the boundary, shortened so neighbouring ramps never overlap.
    """
    base = settings.volume
    # boundaries: (time, level before, level after, fade)
    bounds: list[tuple[float, float, float, float]] = []
    prev_end, prev_level = None, base
    for r in sorted(settings.ranges, key=lambda r: r.start):
        start, end = max(0.0, r.start), min(duration, r.end)
        if end <= start:
            continue
        if prev_end is not None and abs(start - prev_end) < _EPS:
            # back to back: one ramp straight from the previous range's level into this one
            bounds[-1] = (bounds[-1][0], prev_level, r.volume, r.fade)
        else:
            bounds.append((start, base, r.volume, r.fade))
        bounds.append((end, r.volume, base, r.fade))
        prev_end, prev_level = end, r.volume

    points: list[tuple[float, float]] = []
    for i, (t, before, after, fade) in enumerate(bounds):
        room_before = t - (bounds[i - 1][0] if i else 0.0)
        room_after = (bounds[i + 1][0] if i + 1 < len(bounds) else duration) - t
        # first boundary may use all the room before it; between two boundaries each takes half
        half = min(fade / 2, room_before if i == 0 else room_before / 2,
                   room_after if i + 1 == len(bounds) else room_after / 2)
        if before == after:
            continue
        if half <= _EPS:  # no room (e.g. range starting at 0): jump
            points += [(t, before), (t, after)] if t > 0 else [(0.0, after)]
        else:
            points += [(t - half, before), (t + half, after)]
    return points


def gain_expression(points: list[tuple[float, float]], base: float) -> str:
    """ffmpeg ``volume`` expression (evaluated per frame, ``t`` in seconds) for an envelope.

    A flat sum of one term per piece instead of nested ``if``s, so many ranges stay cheap to parse.
    """
    if not points:
        return f"{base:.4f}"
    first, last = points[0], points[-1]
    terms = [f"lt(t,{first[0]:.4f})*{first[1]:.4f}", f"gte(t,{last[0]:.4f})*{last[1]:.4f}"]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t1 - t0 <= _EPS:
            continue
        if abs(v1 - v0) < _EPS:
            piece = f"{v0:.4f}"
        else:
            piece = f"({v0:.4f}+{(v1 - v0) / (t1 - t0):.6f}*(t-{t0:.4f}))"
        terms.append(f"gte(t,{t0:.4f})*lt(t,{t1:.4f})*{piece}")
    return "+".join(terms)


def gain_at(points: list[tuple[float, float]], base: float, t: float) -> float:
    """Same curve as ``gain_expression`` evaluated in Python (tests, and the shape the UI previews)."""
    if not points:
        return base
    if t < points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= t < t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


class MusicMixer:
    """Lays a (looped, loudness-normalised) music track under a rendered highlight. Video is stream-copied."""

    def build_graph(self, settings: MusicSettings, duration: float) -> str:
        expr = gain_expression(envelope(settings, duration), settings.volume)
        fade_in = min(_FADE_IN, duration / 4)
        fade_out = min(_FADE_OUT, duration / 4)
        music = (
            f"[1:a:0]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{duration:.3f},"
            "asetpts=PTS-STARTPTS,loudnorm=I=-16:TP=-1.5:LRA=11,"
            "aformat=sample_rates=48000:channel_layouts=stereo,asetnsamples=n=480,"
            f"volume='{expr}':eval=frame,afade=t=in:d={fade_in:.3f},"
            f"afade=t=out:st={max(0.0, duration - fade_out):.3f}:d={fade_out:.3f}"
        )
        original = "[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo"
        mix = "amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95"
        if settings.mode == "replace":
            return f"{music}[a]"
        if settings.mode == "mix":
            return f"{original}[o];{music}[m];[o][m]{mix}[a]"
        return (  # duck: the original sound pushes the music down while it is loud
            f"{original},asplit=2[o][sc];{music}[m];"
            "[m][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[md];"
            f"[o][md]{mix}[a]"
        )

    def mix(self, base: Path, music: Path, settings: MusicSettings, output: Path) -> Path:
        duration = ffmpeg.probe(base).duration
        settings = settings.validate(duration)
        with tempfile.TemporaryDirectory(prefix="mus_") as tmp:
            graph = Path(tmp) / "graph.txt"  # can be long with many ranges: keep it off the command line
            graph.write_text(self.build_graph(settings, duration), encoding="utf-8")
            ffmpeg.run([
                "-y", "-i", str(base), "-stream_loop", "-1", "-i", str(music),
                "-/filter_complex", str(graph), "-map", "0:v:0", "-map", "[a]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-t", f"{duration:.3f}", "-movflags", "+faststart", str(output),
            ])
        return output
