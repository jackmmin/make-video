from __future__ import annotations

import importlib.util
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..core.models import MediaInfo, TranscriptSegment
from ..core.settings import Settings


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    media: MediaInfo
    step: float
    bins: int
    query: str | None = None


@dataclass(slots=True)
class ExtractionResult:
    features: dict[str, list[float]] = field(default_factory=dict)
    boundaries: list[float] = field(default_factory=list)
    transcript: list[TranscriptSegment] = field(default_factory=list)


class SignalExtractor(ABC):
    """Plugin contract: turn a media file into per-bin feature series.

    To add a new signal (faces, OCR, beat detection, ...) subclass this and decorate with
    ``@register_extractor``; scoring picks it up through the profile weights by feature name.
    """

    name: str = ""
    required_modules: tuple[str, ...] = ()

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @classmethod
    def is_available(cls) -> bool:
        return all(importlib.util.find_spec(m) is not None for m in cls.required_modules)

    @abstractmethod
    def extract(self, ctx: AnalysisContext) -> ExtractionResult: ...


EXTRACTOR_REGISTRY: list[type[SignalExtractor]] = []


def register_extractor(cls: type[SignalExtractor]) -> type[SignalExtractor]:
    EXTRACTOR_REGISTRY.append(cls)
    return cls


def bin_mean(samples: Iterable[tuple[float, float]], bins: int, step: float) -> list[float]:
    sums = [0.0] * bins
    counts = [0] * bins
    for t, v in samples:
        i = min(bins - 1, max(0, int(t / step)))
        sums[i] += v
        counts[i] += 1
    return [s / c if c else 0.0 for s, c in zip(sums, counts)]
