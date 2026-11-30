from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

# Shared selection knobs: the two presets differ only in output frame size.
_WEIGHTS = {"motion": 0.30, "loudness": 0.20, "loudness_spike": 0.25,
            "speech": 0.10, "semantic": 0.60, "keyword": 0.40}


@dataclass(frozen=True, slots=True)
class EditProfile:
    """A preset: every knob that shapes the edit lives here, so presets are data, not code."""

    name: str
    label: str
    description: str = ""
    target_duration: float = 600.0  # upper bound only — the edit stops early when good scenes run out
    clip_min: float = 4.0
    clip_max: float = 20.0
    min_gap: float = 2.0  # min seconds between selected clips (avoids near-duplicates)
    min_score: float = 0.3  # candidates scoring below this (0..1) are 'dead air' and never used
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
        return replace(self, target_duration=max(target_duration, self.clip_min))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_PROFILES: tuple[EditProfile, ...] = (
    EditProfile(name="landscape", label="16:9", width=1920, height=1080, weights=dict(_WEIGHTS)),
    EditProfile(name="portrait", label="9:16", width=1080, height=1920, weights=dict(_WEIGHTS)),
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
