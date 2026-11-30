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
    """Per-bin feature series for one source video (bin = ``step`` seconds)."""

    duration: float
    step: float
    features: dict[str, list[float]] = field(default_factory=dict)
    boundaries: list[float] = field(default_factory=list)  # scene cut times
    transcript: list[TranscriptSegment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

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
        )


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
