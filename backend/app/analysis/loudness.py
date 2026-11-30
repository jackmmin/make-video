from __future__ import annotations

from ..core.ffmpeg import metadata_samples
from .base import AnalysisContext, ExtractionResult, SignalExtractor, bin_mean, register_extractor

_RATE = 8000
_FLOOR_DB = -60.0


@register_extractor
class LoudnessExtractor(SignalExtractor):
    """Per-second RMS loudness, plus 'spike' = how far a second rises above its local average."""

    name = "loudness"
    SPIKE_RADIUS_BINS = 15

    def extract(self, ctx: AnalysisContext) -> ExtractionResult:
        if not ctx.media.has_audio:
            return ExtractionResult()
        af = (
            f"aresample={_RATE},asetnsamples=n={int(_RATE * ctx.step)}:p=0,"
            "astats=metadata=1:reset=1,"
            "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-"
        )
        samples = metadata_samples(
            ["-i", ctx.media.path, "-vn", "-sn", "-ac", "1", "-af", af, "-f", "null", "-"],
            "lavfi.astats.Overall.RMS_level",
        )
        level = bin_mean(((t, self._to_unit(db)) for t, db in samples), ctx.bins, ctx.step)
        return ExtractionResult(features={"loudness": level, "loudness_spike": self._spikes(level)})

    @staticmethod
    def _to_unit(db: float) -> float:
        return min(1.0, max(0.0, (db - _FLOOR_DB) / -_FLOOR_DB))

    def _spikes(self, level: list[float]) -> list[float]:
        n, r = len(level), self.SPIKE_RADIUS_BINS
        prefix = [0.0]
        for v in level:
            prefix.append(prefix[-1] + v)
        out = []
        for i, v in enumerate(level):
            lo, hi = max(0, i - r), min(n, i + r + 1)
            out.append(max(0.0, v - (prefix[hi] - prefix[lo]) / (hi - lo)))
        return out
