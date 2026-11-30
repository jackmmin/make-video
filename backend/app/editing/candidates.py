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

        # a junction rarely falls on a bin edge: clips starting in that bin begin at the junction itself
        junction_at = {int(j / step): j for j in timeline.junctions}
        candidates: list[Clip] = []
        for lo, hi in self._scenes(timeline, min_bins, len(scores)):
            length = min(max_bins, hi - lo)
            for start in range(lo, hi - length + 1):
                end = start + length
                mean = (prefix[end] - prefix[start]) / length
                peak = max(scores[start:end])
                score = (1 - _PEAK_WEIGHT) * mean + _PEAK_WEIGHT * peak
                begin = max(start * step, junction_at.get(start, 0.0))
                candidates.append(Clip(begin, min(end * step, timeline.duration), score))
        return candidates

    @classmethod
    def _scenes(cls, timeline: Timeline, min_bins: int, total_bins: int) -> list[tuple[int, int]]:
        """Scene ranges in bins. Source junctions are hard walls (a scene never spans two files);
        inside one source, scenes shorter than clip_min are merged into the following one."""
        step = timeline.step
        walls = sorted({0, total_bins, *(int(j / step) for j in timeline.junctions if 0 < j < timeline.duration)})
        scenes: list[tuple[int, int]] = []
        for lo, hi in zip(walls, walls[1:]):
            if hi <= lo:
                continue
            cuts = [int(c / step) for c in timeline.boundaries if lo * step < c < hi * step]
            scenes.extend(cls._merge_short(lo, hi, cuts, min_bins))
        return scenes

    @staticmethod
    def _merge_short(lo: int, hi: int, cuts: list[int], min_bins: int) -> list[tuple[int, int]]:
        scenes: list[tuple[int, int]] = []
        start = lo
        for cut in [*sorted(c for c in cuts if lo < c < hi), hi]:
            if cut - start >= min_bins:  # shorter scenes keep growing into the next cut
                scenes.append((start, cut))
                start = cut
        if start < hi:  # leftover short tail: absorb into the previous scene
            if scenes:
                scenes[-1] = (scenes[-1][0], hi)
            else:
                scenes.append((lo, hi))
        return scenes
