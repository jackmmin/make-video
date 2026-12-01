from __future__ import annotations

import json
import subprocess
from array import array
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


def probe_audio(path: str | Path) -> float:
    """Duration of a file that must contain an audio stream (music: audio-only files have no video)."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode:
        raise FFmpegError(f"ffprobe failed: {proc.stderr.strip()[-500:]}")
    data = json.loads(proc.stdout)
    if not any(s.get("codec_type") == "audio" for s in data.get("streams", [])):
        raise FFmpegError("No audio stream found")
    duration = float(data.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise FFmpegError("Audio has no duration")
    return duration


_PEAK_RATE = 2000  # samples/s decoded for waveforms: plenty for a drawing, cheap for hour-long files


def waveform_peaks(path: str | Path, per_second: int = 20, max_bins: int = 6000) -> dict[str, object]:
    """Peak level (0..1, normalised to the loudest bin) of the first audio stream, ``per_second`` bins
    per second. A file without audio gives an empty list."""
    proc = subprocess.run(
        [*_BASE, "-i", str(path), "-map", "0:a:0?", "-ac", "1", "-ar", str(_PEAK_RATE), "-f", "s16le", "-"],
        capture_output=True,
    )
    if proc.returncode:
        raise FFmpegError(proc.stderr.decode(errors="replace").strip()[-2000:])
    samples = array("h")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    duration = len(samples) / _PEAK_RATE
    if not samples:
        return {"duration": duration, "peaks": []}
    bins = max(1, min(max_bins, round(duration * per_second)))
    size = len(samples) / bins
    peaks = []
    for i in range(bins):
        chunk = samples[int(i * size): max(int((i + 1) * size), int(i * size) + 1)]
        peaks.append(max(max(chunk), -min(chunk)))
    top = max(peaks) or 1
    return {"duration": duration, "peaks": [round(p / top, 3) for p in peaks]}


def integrated_loudness(path: str | Path) -> float | None:
    """EBU R128 integrated loudness (LUFS) of the first audio stream; None if it cannot be measured."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:a:0", "-af", "ebur128",
         "-f", "null", "-"], capture_output=True, text=True,
    )
    summary = proc.stderr.rsplit("Summary:", 1)[-1]
    for line in summary.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "I:" and parts[2] == "LUFS":
            try:
                value = float(parts[1])
            except ValueError:
                return None
            return value if value > -70 else None
    return None


@lru_cache(maxsize=1)
def has_encoder(name: str) -> bool:
    out = subprocess.run([*_BASE, "-encoders"], capture_output=True, text=True).stdout
    return f" {name} " in out
