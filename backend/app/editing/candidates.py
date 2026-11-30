from __future__ import annotations

import math

from ..core.models import Clip, Timeline
from ..core.profiles import EditProfile

_PEAK_WEIGHT = 0.3


class CandidateGenerator:
    """Builds clip candidates inside scene boundaries with sliding windows (O(n) via prefix sums)."""

    def generate(self, timeline: Timeline, scores: list[float], profile: EditProfile) -> list[Clip]:
        step = timeline.step
        min_bins = max(1, math.ceil(profile.clip_min / step))
        max_bins = max(min_bins, int(profile.clip_max / step))
        prefix = [0.0]
        for s in scores:
            prefix.append(prefix[-1] + s)

        candidates: list[Clip] = []
        for lo, hi in self._scenes(timeline, min_bins, len(scores)):
            length = min(max_bins, hi - lo)
            for start in range(lo, hi - length + 1):
                end = start + length
                mean = (prefix[end] - prefix[start]) / length
                peak = max(scores[start:end])
                score = (1 - _PEAK_WEIGHT) * mean + _PEAK_WEIGHT * peak
                candidates.append(Clip(start * step, min(end * step, timeline.duration), score))
        return candidates

    @staticmethod
    def _scenes(timeline: Timeline, min_bins: int, total_bins: int) -> list[tuple[int, int]]:
        """Scene ranges in bins; scenes shorter than clip_min are merged into the following one."""
        step = timeline.step
        cuts = [0] + [int(c / step) for c in timeline.boundaries if 0 < c < timeline.duration] + [total_bins]
        scenes: list[tuple[int, int]] = []
        start = 0
        for cut in cuts[1:]:
            if cut - start >= min_bins:  # shorter scenes keep growing into the next cut
                scenes.append((start, cut))
                start = cut
        if start < total_bins:  # leftover short tail: absorb into the previous scene
            if scenes:
                scenes[-1] = (scenes[-1][0], total_bins)
            else:
                scenes.append((0, total_bins))
        return scenes
