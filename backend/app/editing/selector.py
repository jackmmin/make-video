from __future__ import annotations

from ..core.models import Clip
from ..core.profiles import EditProfile


class GreedySelector:
    """Highest score first, subject to: quality floor, no overlap/min gap, per-bucket cap, budget.

    The target duration is only an upper bound: candidates below ``profile.min_score`` (silence,
    static shots) are never used, so a short or dull source yields a shorter edit instead of filler.
    """

    def select(self, candidates: list[Clip], profile: EditProfile, source_duration: float) -> list[Clip]:
        budget = profile.target_duration
        candidates = [c for c in candidates if c.score >= profile.min_score]
        bucket_len = source_duration / max(1, profile.buckets)
        # a bucket must always be able to hold at least one full clip, even for tiny budgets
        bucket_cap = max(profile.clip_max, profile.bucket_cap_ratio * budget / max(1, profile.buckets))
        bucket_used: dict[int, float] = {}
        chosen: list[Clip] = []
        total = 0.0

        for cand in sorted(candidates, key=lambda c: c.score, reverse=True):
            remaining = budget - total
            if remaining < profile.clip_min:
                break
            if any(cand.overlaps(c, profile.min_gap) for c in chosen):
                continue
            bucket = int(cand.start / bucket_len) if bucket_len > 0 else 0
            used = bucket_used.get(bucket, 0.0)
            length = min(cand.duration, remaining, bucket_cap - used)  # trim instead of rejecting
            if length < profile.clip_min:
                continue
            clip = Clip(cand.start, cand.start + length, cand.score)
            chosen.append(clip)
            total += clip.duration
            bucket_used[bucket] = used + clip.duration
        return chosen
