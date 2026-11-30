from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    has_audio: bool


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    start: float
    end: float
    text: str


@dataclass(slots=True)
class Timeline:
    """Per-bin feature series (bin = ``step`` seconds).

    With several uploaded videos this is one *virtual* timeline: the sources played back to back.
    ``junctions`` are the times where one source ends and the next begins; clips never span them.
    """

    duration: float
    step: float
    features: dict[str, list[float]] = field(default_factory=dict)
    boundaries: list[float] = field(default_factory=list)  # scene cut times
    transcript: list[TranscriptSegment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    junctions: list[float] = field(default_factory=list)

    @property
    def bins(self) -> int:
        return max(1, math.ceil(self.duration / self.step))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Timeline":
        return cls(
            duration=data["duration"],
            step=data["step"],
            features=data["features"],
            boundaries=data["boundaries"],
            transcript=[TranscriptSegment(**t) for t in data["transcript"]],
            warnings=data.get("warnings", []),
            junctions=data.get("junctions", []),
        )

    @classmethod
    def concat(cls, parts: list["Timeline"], labels: list[str] | None = None) -> "Timeline":
        """Join per-source timelines back to back into one virtual timeline.

        Bins are re-sampled on the combined clock so a source whose length is not a multiple of
        ``step`` cannot shift the bins of the sources after it. A feature missing from one source
        (e.g. loudness of a silent clip) reads as 0 there.
        """
        if len(parts) == 1:
            return parts[0]
        step = parts[0].step
        offsets = source_offsets([p.duration for p in parts])
        total = offsets[-1] + parts[-1].duration
        merged = cls(duration=total, step=step, junctions=offsets[1:])
        names = sorted({name for p in parts for name in p.features})
        for name in names:
            merged.features[name] = [0.0] * merged.bins
        for b in range(merged.bins):
            i = locate_source(offsets, b * step)
            part = parts[i]
            local = min(part.bins - 1, int((b * step - offsets[i]) / step))
            for name in names:
                series = part.features.get(name)
                if series:
                    merged.features[name][b] = series[min(local, len(series) - 1)]
        for i, (part, off) in enumerate(zip(parts, offsets)):
            label = labels[i] if labels else f"영상 {i + 1}"
            merged.boundaries.extend(off + c for c in part.boundaries)
            merged.transcript.extend(TranscriptSegment(off + s.start, off + s.end, s.text) for s in part.transcript)
            merged.warnings.extend(f"[{label}] {w}" for w in part.warnings)
        merged.boundaries = sorted(set(merged.boundaries) | set(merged.junctions))
        return merged


def source_offsets(durations: list[float]) -> list[float]:
    """Start time of each source on the combined timeline."""
    offsets, t = [], 0.0
    for d in durations:
        offsets.append(t)
        t += d
    return offsets


def locate_source(offsets: list[float], t: float) -> int:
    """Index of the source that contains combined time ``t``."""
    i = 0
    while i + 1 < len(offsets) and t >= offsets[i + 1]:
        i += 1
    return i


@dataclass(frozen=True, slots=True)
class SourceSegment:
    """A clip resolved to one physical file: ``source`` index and local start/end seconds."""

    source: int
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def resolve_clips(clips: "list[Clip]", durations: list[float], min_len: float = 0.05) -> list[SourceSegment]:
    """Map combined-timeline clips to per-file segments, splitting any clip that crosses a junction
    (possible after manual editing)."""
    offsets = source_offsets(durations)
    out: list[SourceSegment] = []
    for clip in clips:
        t = clip.start
        while clip.end - t > min_len:
            i = locate_source(offsets, t)
            end = min(clip.end, offsets[i] + durations[i])
            if end - t > min_len:
                out.append(SourceSegment(i, t - offsets[i], end - offsets[i]))
            if i + 1 >= len(offsets):
                break
            t = max(end, offsets[i + 1])
    return out


@dataclass(slots=True)
class Clip:
    start: float
    end: float
    score: float = 0.0

    @property
    def duration(self) -> float:
        return self.end - self.start

    def overlaps(self, other: "Clip", gap: float = 0.0) -> bool:
        return self.start < other.end + gap and other.start < self.end + gap


@dataclass(slots=True)
class Plan:
    profile: str
    clips: list[Clip]
    warnings: list[str] = field(default_factory=list)

    @property
    def total_duration(self) -> float:
        return sum(c.duration for c in self.clips)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "clips": [asdict(c) for c in self.clips],
            "total_duration": self.total_duration,
            "warnings": self.warnings,
        }
