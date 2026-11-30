from __future__ import annotations

from ..core.models import Timeline


def _percentile(sorted_values: list[float], q: float) -> float:
    return sorted_values[min(len(sorted_values) - 1, int(q * (len(sorted_values) - 1) + 0.5))]


def robust_normalize(series: list[float]) -> list[float]:
    """Map to [0, 1] using the 5th/95th percentiles so a single outlier can't flatten everything."""
    ordered = sorted(series)
    lo, hi = _percentile(ordered, 0.05), _percentile(ordered, 0.95)
    span = hi - lo
    if span < 1e-9:
        return [0.0] * len(series)
    return [min(1.0, max(0.0, (v - lo) / span)) for v in series]


class ScoreCalculator:
    """Weighted blend of normalized features; features absent from the timeline are skipped."""

    def __init__(self, weights: dict[str, float]) -> None:
        self._weights = weights

    def active_weights(self, timeline: Timeline) -> dict[str, float]:
        return {k: w for k, w in self._weights.items() if w > 0 and k in timeline.features}

    def compute(self, timeline: Timeline) -> list[float]:
        active = self.active_weights(timeline)
        if not active:
            raise ValueError("프로필 가중치와 일치하는 분석 신호가 없습니다")
        total = sum(active.values())
        scores = [0.0] * timeline.bins
        for name, weight in active.items():
            series = robust_normalize(timeline.features[name])
            factor = weight / total
            for i in range(min(len(scores), len(series))):
                scores[i] += series[i] * factor
        return scores
