from __future__ import annotations

import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..core import ffmpeg
from ..core.models import Clip, MediaInfo, SourceSegment, resolve_clips
from ..core.profiles import EditProfile
from ..core.settings import Settings

ProgressCallback = Callable[[str, float], None]
_FADE = 0.25
_BLUR_SCALE = 4  # background is blurred at 1/4 size, then upscaled (cheap, and looks the same)


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


class HighlightRenderer:
    """Encodes each clip in parallel to identical parameters, then joins them losslessly (concat copy).

    Clips are on the combined timeline of all uploaded sources; each is resolved to its file first.
    Sources whose aspect ratio differs from the output are fitted whole on a blurred copy of themselves.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def render(
        self,
        medias: Sequence[MediaInfo],
        clips: Sequence[Clip],
        profile: EditProfile,
        output: Path,
        progress: ProgressCallback | None = None,
    ) -> Path:
        segments = resolve_clips(list(clips), [m.duration for m in medias])
        if not segments:
            raise ValueError("렌더링할 클립이 없습니다")
        report = progress or (lambda *_: None)
        output.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="hl_") as tmp:
            parts = [Path(tmp) / f"part_{i:04d}.mp4" for i in range(len(segments))]
            done = 0
            with ThreadPoolExecutor(max_workers=self._settings.render_workers) as pool:
                futures = [
                    pool.submit(self._encode, medias[s.source], s, p, profile) for s, p in zip(segments, parts)
                ]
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

    @staticmethod
    def _video_graph(w: int, h: int, fps: int) -> str:
        """Foreground: whole frame fitted inside WxH. Background: same frame cropped to fill WxH and
        blurred. When the source already has the output's aspect ratio the foreground covers it all."""
        bw, bh = _even(w / _BLUR_SCALE), _even(h / _BLUR_SCALE)
        return (
            "[0:v:0]split=2[bg][fg];"
            f"[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"boxblur=10:2,scale={w}:{h},setsar=1[bgb];"
            f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p[v]"
        )

    def _encode(self, media: MediaInfo, seg: SourceSegment, out: Path, profile: EditProfile) -> None:
        dur = seg.duration
        fade = min(_FADE, dur / 4)
        args = ["-y", "-ss", f"{seg.start:.3f}", "-t", f"{dur:.3f}", "-i", media.path]
        if media.has_audio:
            audio_in = "0:a:0"
        else:  # keep every part's audio layout identical so concat-copy stays valid
            args += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            audio_in = "1:a:0"
        graph = (
            self._video_graph(profile.width, profile.height, profile.fps)
            + f";[{audio_in}]aresample=48000,afade=t=in:d={fade:.3f},"
            f"afade=t=out:st={max(0.0, dur - fade):.3f}:d={fade:.3f}[a]"
        )
        ffmpeg.run([
            *args, "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *self._encoder_args(),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-t", f"{dur:.3f}", str(out),
        ])
