from __future__ import annotations

import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..core import ffmpeg
from ..core.models import Clip, MediaInfo
from ..core.profiles import EditProfile
from ..core.settings import Settings

ProgressCallback = Callable[[str, float], None]
_FADE = 0.25


class HighlightRenderer:
    """Encodes each clip in parallel to identical parameters, then joins them losslessly (concat copy)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def render(
        self,
        media: MediaInfo,
        clips: Sequence[Clip],
        profile: EditProfile,
        output: Path,
        progress: ProgressCallback | None = None,
    ) -> Path:
        if not clips:
            raise ValueError("렌더링할 클립이 없습니다")
        report = progress or (lambda *_: None)
        output.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="hl_") as tmp:
            parts = [Path(tmp) / f"part_{i:04d}.mp4" for i in range(len(clips))]
            done = 0
            with ThreadPoolExecutor(max_workers=self._settings.render_workers) as pool:
                futures = [pool.submit(self._encode, media, c, p, profile) for c, p in zip(clips, parts)]
                for future in futures:
                    future.result()
                    done += 1
                    report("rendering", done / len(futures) * 0.95)

            listing = Path(tmp) / "list.txt"
            listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
            ffmpeg.run(["-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                        "-movflags", "+faststart", str(output)])
        report("rendering", 1.0)
        return output

    def _encoder_args(self) -> list[str]:
        name = self._settings.encoder
        if name == "auto":
            name = "h264_nvenc" if ffmpeg.has_encoder("h264_nvenc") else "libx264"
        if name == "h264_nvenc":
            return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21"]
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]

    def _encode(self, media: MediaInfo, clip: Clip, out: Path, profile: EditProfile) -> None:
        w, h, dur = profile.width, profile.height, clip.duration
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={profile.fps}"
        )
        af = f"afade=t=in:d={_FADE},afade=t=out:st={max(0.0, dur - _FADE):.3f}:d={_FADE}"
        args = ["-y", "-ss", f"{clip.start:.3f}", "-t", f"{dur:.3f}", "-i", media.path]
        if media.has_audio:
            maps = ["-map", "0:v:0", "-map", "0:a:0"]
        else:  # keep every part's audio layout identical so concat-copy stays valid
            args += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            maps = ["-map", "0:v:0", "-map", "1:a:0"]
        ffmpeg.run([
            *args, *maps, "-vf", vf, "-af", af, *self._encoder_args(),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-t", f"{dur:.3f}", str(out),
        ])
