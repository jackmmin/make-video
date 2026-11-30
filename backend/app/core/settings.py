from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime configuration (environment driven, immutable)."""

    data_dir: Path
    profiles_dir: Path
    analysis_step: float = 1.0  # seconds per timeline bin
    whisper_model: str = "small"
    clip_model: str = "openai/clip-vit-base-patch32"
    encoder: str = "libx264"  # "libx264" | "h264_nvenc" | "auto"
    render_workers: int = max(1, (os.cpu_count() or 2) // 2)
    max_files: int = 20  # videos per upload
    max_file_bytes: int = 5 * 1024**3  # 5 GB per video

    @classmethod
    def from_env(cls) -> "Settings":
        root = Path(__file__).resolve().parents[2]
        return cls(
            max_files=int(os.getenv("STUDIO_MAX_FILES", "20")),
            max_file_bytes=int(float(os.getenv("STUDIO_MAX_FILE_GB", "5")) * 1024**3),
            data_dir=Path(os.getenv("STUDIO_DATA_DIR", root / "data")),
            profiles_dir=Path(os.getenv("STUDIO_PROFILES_DIR", root / "profiles")),
            whisper_model=os.getenv("STUDIO_WHISPER_MODEL", "small"),
            clip_model=os.getenv("STUDIO_CLIP_MODEL", "openai/clip-vit-base-patch32"),
            encoder=os.getenv("STUDIO_ENCODER", "libx264"),
        )
