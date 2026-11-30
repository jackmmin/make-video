from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class EditProfile:
    """A 'trend preset': every knob that shapes the edit lives here, so presets are data, not code."""

    name: str
    label: str
    description: str = ""
    target_duration: float = 600.0
    hard_max_duration: float = 900.0
    clip_min: float = 4.0
    clip_max: float = 20.0
    min_gap: float = 2.0  # min seconds between selected clips (avoids near-duplicates)
    buckets: int = 10  # source is split in N parts so highlights spread across the video
    bucket_cap_ratio: float = 2.5  # one bucket may take at most ratio * (target / buckets)
    order: str = "chronological"  # key of editing.ordering registry
    width: int = 1920
    height: int = 1080
    fps: int = 30
    weights: dict[str, float] = field(default_factory=dict)

    def with_overrides(self, target_duration: float | None = None) -> "EditProfile":
        if target_duration is None:
            return self
        target = min(max(target_duration, self.clip_min), self.hard_max_duration)
        return replace(self, target_duration=target)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_PROFILES: tuple[EditProfile, ...] = (
    EditProfile(
        name="longform_highlight",
        label="유튜브 롱폼 하이라이트 (16:9, ~10분)",
        description="10분 내외, 최대 15분. 영상 전체에서 고르게 주요 장면을 선별",
        target_duration=600,
        weights={"motion": 0.30, "loudness": 0.20, "loudness_spike": 0.25,
                 "speech": 0.10, "semantic": 0.60, "keyword": 0.40},
    ),
    EditProfile(
        name="mid_highlight",
        label="유튜브 하이라이트 (16:9, ~5분)",
        description="5분 내외의 압축 하이라이트",
        target_duration=300,
        clip_max=15,
        weights={"motion": 0.30, "loudness": 0.20, "loudness_spike": 0.30,
                 "speech": 0.05, "semantic": 0.60, "keyword": 0.40},
        order="hook_first",
    ),
)


class ProfileRepository:
    """Built-in presets plus user presets from ``profiles/*.json`` (same schema, override by name)."""

    def __init__(self, user_dir: Path | None = None) -> None:
        self._profiles: dict[str, EditProfile] = {p.name: p for p in DEFAULT_PROFILES}
        if user_dir and user_dir.is_dir():
            for path in sorted(user_dir.glob("*.json")):
                profile = EditProfile(**json.loads(path.read_text(encoding="utf-8")))
                self._profiles[profile.name] = profile

    def get(self, name: str) -> EditProfile:
        try:
            return self._profiles[name]
        except KeyError:
            raise KeyError(f"Unknown profile: {name}") from None

    def all(self) -> list[EditProfile]:
        return list(self._profiles.values())
