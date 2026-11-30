from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..core.models import MediaInfo, Timeline
from ..core.settings import Settings
from . import loudness, motion, semantic, speech  # noqa: F401  (import registers the extractors)
from .base import EXTRACTOR_REGISTRY, AnalysisContext, SignalExtractor

ProgressCallback = Callable[[str, float], None]
CORE_EXTRACTORS = {"motion", "loudness"}


def build_extractors(settings: Settings) -> list[SignalExtractor]:
    return [cls(settings) for cls in EXTRACTOR_REGISTRY if cls.is_available()]


class TimelineAnalyzer:
    """Runs all extractors concurrently (ffmpeg / model work releases the GIL) and merges results."""

    def __init__(self, extractors: Sequence[SignalExtractor], step: float = 1.0) -> None:
        self._extractors = list(extractors)
        self._step = step

    def analyze(
        self, media: MediaInfo, query: str | None = None, progress: ProgressCallback | None = None
    ) -> Timeline:
        report = progress or (lambda *_: None)
        ctx = AnalysisContext(media=media, step=self._step, bins=max(1, int(media.duration / self._step) + 1), query=query)
        timeline = Timeline(duration=media.duration, step=self._step)
        cuts: set[float] = set()

        with ThreadPoolExecutor(max_workers=max(1, len(self._extractors))) as pool:
            futures = {pool.submit(e.extract, ctx): e for e in self._extractors}
            for done, future in enumerate(as_completed(futures), start=1):
                extractor = futures[future]
                try:
                    result = future.result()
                except Exception as exc:  # one failing plugin must not sink the whole analysis
                    timeline.warnings.append(f"{extractor.name} 분석 실패: {exc}")
                else:
                    timeline.features.update(result.features)
                    timeline.transcript.extend(result.transcript)
                    cuts.update(result.boundaries)
                report("analyzing", done / len(futures))

        if not timeline.features:
            raise RuntimeError("분석 가능한 신호가 없습니다: " + "; ".join(timeline.warnings))
        for core in CORE_EXTRACTORS - {e.name for e in self._extractors}:
            timeline.warnings.append(f"{core} 분석기를 사용할 수 없습니다")
        timeline.boundaries = sorted(cuts)
        timeline.transcript.sort(key=lambda s: s.start)
        return timeline
