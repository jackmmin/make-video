from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

from .models import MediaInfo

_BASE = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]


class FFmpegError(RuntimeError):
    pass


def run(args: Sequence[str]) -> None:
    proc = subprocess.run([*_BASE, *args], capture_output=True, text=True)
    if proc.returncode:
        raise FFmpegError(proc.stderr.strip()[-2000:])


def metadata_samples(args: Sequence[str], key: str) -> list[tuple[float, float]]:
    """Run ffmpeg and stream ``(pts_time, value)`` pairs printed by a ``metadata=print`` filter."""
    samples: list[tuple[float, float]] = []
    time: float | None = None
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([*_BASE, *args], stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1)
        assert proc.stdout is not None
        prefix = f"{key}="
        for line in proc.stdout:
            if "pts_time:" in line:
                time = float(line.rsplit("pts_time:", 1)[1].split()[0])
            elif time is not None and line.startswith(prefix):
                try:
                    samples.append((time, float(line[len(prefix):])))
                except ValueError:
                    pass
        if proc.wait():
            err.seek(0)
            raise FFmpegError(err.read().decode(errors="replace").strip()[-2000:])
    return samples


def probe(path: str | Path) -> MediaInfo:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode:
        raise FFmpegError(f"ffprobe failed: {proc.stderr.strip()[-500:]}")
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise FFmpegError("No video stream found")
    return MediaInfo(
        path=str(path),
        duration=float(data["format"]["duration"]),
        width=int(video["width"]),
        height=int(video["height"]),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


@lru_cache(maxsize=1)
def has_encoder(name: str) -> bool:
    out = subprocess.run([*_BASE, "-encoders"], capture_output=True, text=True).stdout
    return f" {name} " in out
