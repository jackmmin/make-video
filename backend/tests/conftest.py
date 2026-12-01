import subprocess
from pathlib import Path

import pytest

LOUD_RANGES = ((20, 30), (50, 58))  # seconds where the synthetic tone is loud


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory) -> Path:
    """60 s synthetic clip: constant picture, tone that is loud only inside LOUD_RANGES."""
    out = tmp_path_factory.mktemp("media") / "sample.mp4"
    gate = "+".join(f"between(t,{a},{b})" for a, b in LOUD_RANGES)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=60",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=60",
         "-af", f"volume='if({gate},1,0.03)':eval=frame",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out)],
        check=True,
    )
    return out


MUSIC_SECONDS = 7  # shorter than any highlight in the tests: the mixer must loop it


@pytest.fixture(scope="session")
def sample_music(tmp_path_factory) -> Path:
    """7 s steady 1000 Hz tone as an mp3 (audio only, like a real music file)."""
    out = tmp_path_factory.mktemp("music") / "song.mp3"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"sine=frequency=1000:duration={MUSIC_SECONDS}",
         "-c:a", "libmp3lame", "-b:a", "128k", str(out)],
        check=True,
    )
    return out
