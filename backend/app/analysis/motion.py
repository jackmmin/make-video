from __future__ import annotations

from ..core.ffmpeg import metadata_samples
from .base import AnalysisContext, ExtractionResult, SignalExtractor, bin_mean, register_extractor


@register_extractor
class MotionExtractor(SignalExtractor):
    """Frame-difference energy + hard-cut detection from one low-res ffmpeg pass (no extra deps)."""

    name = "motion"
    SAMPLE_FPS = 2
    CUT_THRESHOLD = 0.4
    MIN_CUT_SPACING = 1.0

    def extract(self, ctx: AnalysisContext) -> ExtractionResult:
        vf = (
            f"fps={self.SAMPLE_FPS},scale=160:-2,"
            "select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file=-"
        )
        samples = metadata_samples(
            ["-i", ctx.media.path, "-an", "-sn", "-vf", vf, "-f", "null", "-"], "lavfi.scene_score"
        )
        return ExtractionResult(
            features={"motion": bin_mean(samples, ctx.bins, ctx.step)},
            boundaries=self._cuts(samples),
        )

    def _cuts(self, samples: list[tuple[float, float]]) -> list[float]:
        cuts: list[float] = []
        for t, v in samples:
            if v >= self.CUT_THRESHOLD and (not cuts or t - cuts[-1] >= self.MIN_CUT_SPACING):
                cuts.append(t)
        return cuts
