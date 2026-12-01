"""Background music: volume envelope math and the real ffmpeg mix.

The highlight's own sound is a 440 Hz tone and the music a 1000 Hz tone, so filtering each band
lets the tests measure "how loud is the original" and "how loud is the music" separately.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

from app.core import ffmpeg
from app.editing.music import MusicMixer, MusicSettings, VolumeRange, envelope, gain_at, gain_expression

BASE_SECONDS = 20
LOUD = (5, 10)  # seconds where the highlight's own sound is loud (ducking should kick in)
_ORIGINAL_BAND = "lowpass=f=600,lowpass=f=600,lowpass=f=600"
_MUSIC_BAND = "highpass=f=800,highpass=f=800,highpass=f=800"


@pytest.fixture(scope="module")
def base_video(tmp_path_factory) -> Path:
    """A 'rendered highlight': 20 s of picture with a 440 Hz tone, loud only inside LOUD."""
    out = tmp_path_factory.mktemp("base") / "base.mp4"
    a, b = LOUD
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=25:duration={BASE_SECONDS}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={BASE_SECONDS}",
         "-af", f"volume='if(between(t,{a},{b}),0.8,0.01)':eval=frame",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(out)],
        check=True,
    )
    return out


def level(path: Path, band: str, start: float, end: float) -> float:
    """Mean volume (dB) of one frequency band between start and end seconds."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-ss", str(start), "-t", str(end - start), "-i", str(path),
         "-map", "0:a:0", "-af", f"{band},volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    return float(re.search(r"mean_volume: (-?[\d.]+|-inf) dB", proc.stderr).group(1).replace("-inf", "-200"))


def video_packets(path: Path) -> list[str]:
    """Size of every video packet: identical lists mean the video was stream-copied, not re-encoded."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=size",
         "-of", "json", str(path)], capture_output=True, text=True, check=True,
    ).stdout
    return [p["size"] for p in json.loads(out)["packets"]]


def mix(base: Path, music: Path, tmp_path: Path, **kw) -> Path:
    return MusicMixer().mix(base, music, MusicSettings(**kw), tmp_path / "out.mp4")


# ---- envelope (pure math) ----------------------------------------------------------------------------
def py_eval(expr: str, t: float) -> float:
    """Evaluate the ffmpeg expression with Python stand-ins for its functions."""
    env = {"lt": lambda a, b: float(a < b), "gte": lambda a, b: float(a >= b), "t": t}
    return eval(expr, {"__builtins__": {}}, env)


def test_no_ranges_is_the_overall_volume():
    s = MusicSettings(volume=0.3)
    assert envelope(s, 60) == []
    assert gain_expression([], 0.3) == "0.3000"


def test_single_range_ramps_in_and_out_around_its_edges():
    s = MusicSettings(volume=0.3, ranges=(VolumeRange(10, 20, 0.9, fade=1.0),))
    pts = envelope(s, 60)
    assert gain_at(pts, 0.3, 5) == pytest.approx(0.3)
    assert gain_at(pts, 0.3, 10) == pytest.approx(0.6)  # halfway through the ramp at the boundary
    assert gain_at(pts, 0.3, 15) == pytest.approx(0.9)
    assert gain_at(pts, 0.3, 20) == pytest.approx(0.6)
    assert gain_at(pts, 0.3, 30) == pytest.approx(0.3)


def test_back_to_back_ranges_go_straight_from_one_level_to_the_next():
    s = MusicSettings(volume=0.3, ranges=(VolumeRange(10, 20, 0.0), VolumeRange(20, 30, 1.0)))
    pts = envelope(s, 60)
    samples = [gain_at(pts, 0.3, 19.5 + i / 100) for i in range(101)]  # 19.5 .. 20.5
    assert samples == sorted(samples)  # monotonic: no dip back to 0.3 between them
    assert gain_at(pts, 0.3, 15) == pytest.approx(0.0) and gain_at(pts, 0.3, 25) == pytest.approx(1.0)


def test_ranges_at_the_very_start_and_end_hold_their_level_there():
    s = MusicSettings(volume=0.3, ranges=(VolumeRange(0, 5, 0.0), VolumeRange(55, 60, 1.0)))
    pts = envelope(s, 60)
    assert gain_at(pts, 0.3, 0) == pytest.approx(0.0)
    assert gain_at(pts, 0.3, 59.99) == pytest.approx(1.0)
    assert gain_at(pts, 0.3, 30) == pytest.approx(0.3)


def test_short_ranges_shrink_their_fades_so_ramps_never_overlap():
    s = MusicSettings(volume=0.5, ranges=(VolumeRange(10, 10.2, 0.0, fade=2.0),))
    pts = envelope(s, 60)
    times = [t for t, _ in pts]
    assert times == sorted(times)
    assert gain_at(pts, 0.5, 10.1) == pytest.approx(0.0)


def test_ffmpeg_expression_matches_the_python_curve():
    s = MusicSettings(volume=0.3, ranges=(
        VolumeRange(0, 4, 0.1), VolumeRange(10, 20, 0.9, fade=1.5), VolumeRange(20, 22, 0.0),
        VolumeRange(40, 59, 0.6, fade=0)))
    pts = envelope(s, 59)
    expr = gain_expression(pts, 0.3)
    for i in range(0, 590):
        t = i / 10
        assert py_eval(expr, t) == pytest.approx(gain_at(pts, 0.3, t), abs=1e-3), t


# ---- validation -------------------------------------------------------------------------------------
@pytest.mark.parametrize("settings, message", [
    (MusicSettings(mode="loud"), "믹스 방식"),
    (MusicSettings(volume=1.5), "음악 볼륨"),
    (MusicSettings(ranges=(VolumeRange(5, 3, 0.5),)), "시작보다 뒤"),
    (MusicSettings(ranges=(VolumeRange(50, 70, 0.5),)), "완성본 길이"),
    (MusicSettings(ranges=(VolumeRange(10, 20, 0.5), VolumeRange(15, 25, 0.5))), "겹칠 수 없습니다"),
    (MusicSettings(ranges=(VolumeRange(10, 20, 2.0),)), "구간 볼륨"),
])
def test_invalid_settings_are_rejected(settings, message):
    with pytest.raises(ValueError, match=message):
        settings.validate(60)


def test_validate_sorts_ranges_and_allows_touching_ones():
    s = MusicSettings(ranges=(VolumeRange(20, 30, 0.5), VolumeRange(10, 20, 0.1))).validate(60)
    assert [r.start for r in s.ranges] == [10, 20]


def test_fitted_cuts_ranges_to_a_shorter_highlight():
    s = MusicSettings(ranges=(VolumeRange(5, 10, 0.1), VolumeRange(25, 40, 0.5), VolumeRange(50, 55, 1)))
    fitted, changed = s.fitted(30)
    assert changed and [(r.start, r.end) for r in fitted.ranges] == [(5, 10), (25, 30)]
    assert s.fitted(60) == (s, False)


# ---- real mixing ------------------------------------------------------------------------------------
def test_mix_keeps_length_and_copies_the_video(base_video, sample_music, tmp_path):
    out = mix(base_video, sample_music, tmp_path, mode="mix")
    assert ffmpeg.probe(out).duration == pytest.approx(BASE_SECONDS, abs=0.1)
    assert video_packets(out) == video_packets(base_video)


def test_replace_drops_the_original_sound(base_video, sample_music, tmp_path):
    out = mix(base_video, sample_music, tmp_path, mode="replace", volume=1.0)
    assert level(base_video, _ORIGINAL_BAND, 6, 9) > -35
    # some music leaks through the low band filter, but the loud original part is gone: that part
    # now measures the same as a quiet one
    assert level(out, _ORIGINAL_BAND, 6, 9) == pytest.approx(level(out, _ORIGINAL_BAND, 13, 16), abs=1.5)
    assert level(out, _ORIGINAL_BAND, 6, 9) < level(base_video, _ORIGINAL_BAND, 6, 9) - 12
    assert level(out, _MUSIC_BAND, 6, 9) > -30


def test_mix_keeps_both_and_short_music_loops_to_the_end(base_video, sample_music, tmp_path):
    out = mix(base_video, sample_music, tmp_path, mode="mix", volume=0.5)
    assert level(out, _ORIGINAL_BAND, 6, 9) == pytest.approx(level(base_video, _ORIGINAL_BAND, 6, 9), abs=3)
    early, late = level(out, _MUSIC_BAND, 2, 4), level(out, _MUSIC_BAND, 15, 17)  # music is only 7 s long
    assert early > -40 and late == pytest.approx(early, abs=3)


def test_duck_lowers_the_music_while_the_original_is_loud(base_video, sample_music, tmp_path):
    out = mix(base_video, sample_music, tmp_path, mode="duck", volume=0.5)
    under_loud = level(out, _MUSIC_BAND, LOUD[0] + 1, LOUD[1] - 1)
    in_quiet = level(out, _MUSIC_BAND, 13, 17)
    assert under_loud < in_quiet - 4


def test_volume_ranges_change_the_music_only_inside_them(base_video, sample_music, tmp_path):
    ranges = (VolumeRange(12, 16, 0.0), VolumeRange(2, 4, 1.0))
    out = mix(base_video, sample_music, tmp_path, mode="mix", volume=0.25, ranges=ranges)
    normal = level(out, _MUSIC_BAND, 17, 18.5)
    assert level(out, _MUSIC_BAND, 12.5, 15.5) < normal - 40  # muted range
    assert level(out, _MUSIC_BAND, 2.3, 3.7) == pytest.approx(normal + 12, abs=2)  # 0.25 → 1.0 is +12 dB
    assert level(out, _ORIGINAL_BAND, 6, 9) == pytest.approx(level(base_video, _ORIGINAL_BAND, 6, 9), abs=3)


def test_waveform_peaks_follow_the_loud_part(base_video):
    data = ffmpeg.waveform_peaks(base_video, per_second=10)
    peaks = data["peaks"]
    assert data["duration"] == pytest.approx(BASE_SECONDS, abs=0.1) and len(peaks) == 200
    assert max(peaks) == 1 and min(peaks[60:90]) > 0.5 and max(peaks[130:180]) < 0.1


def test_probe_audio_rejects_files_without_sound(tmp_path, sample_music):
    assert ffmpeg.probe_audio(sample_music) == pytest.approx(7, abs=0.2)
    junk = tmp_path / "notes.txt"
    junk.write_text("not music")
    with pytest.raises(ffmpeg.FFmpegError):
        ffmpeg.probe_audio(junk)


def test_integrated_loudness_of_music(sample_music, tmp_path):
    lufs = ffmpeg.integrated_loudness(sample_music)
    assert lufs is not None and -40 < lufs < 0
    silent = tmp_path / "silent.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=d=2", str(silent)], check=True)
    assert ffmpeg.integrated_loudness(silent) is None
