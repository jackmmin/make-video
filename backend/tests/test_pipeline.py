from dataclasses import replace

import pytest

from app.analysis.analyzer import TimelineAnalyzer, build_extractors
from app.core import ffmpeg
from app.core.models import Clip, Timeline
from app.core.profiles import DEFAULT_PROFILES, EditProfile
from app.core.settings import Settings
from app.editing.candidates import CandidateGenerator
from app.editing.ordering import HookFirstOrder
from app.editing.renderer import HighlightRenderer
from app.editing.scoring import ScoreCalculator, robust_normalize
from app.editing.selector import GreedySelector
from app.services.pipeline import HighlightPipeline
from tests.conftest import LOUD_RANGES

PROFILE = EditProfile(
    name="t", label="t", target_duration=18, hard_max_duration=30, clip_min=3, clip_max=8,
    buckets=4, width=640, height=360, fps=25,
    weights={"loudness": 0.5, "loudness_spike": 0.5},
)


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, profiles_dir=tmp_path / "p", render_workers=2)


@pytest.fixture
def pipeline(settings):
    return HighlightPipeline(TimelineAnalyzer(build_extractors(settings)), HighlightRenderer(settings))


def test_analysis_detects_loud_sections(sample_video, pipeline):
    timeline = pipeline.analyze(ffmpeg.probe(sample_video), query=None)
    loud = timeline.features["loudness"]
    assert len(loud) >= 60
    assert min(loud[22:28]) > 3 * max(loud[2:15])


def test_plan_picks_loud_parts_within_budget(sample_video, pipeline):
    media = ffmpeg.probe(sample_video)
    plan = pipeline.plan(pipeline.analyze(media, None), PROFILE)
    assert 0 < plan.total_duration <= PROFILE.target_duration + 1e-6
    inside = sum(
        1 for c in plan.clips if any(a - 1 <= (c.start + c.end) / 2 <= b + 1 for a, b in LOUD_RANGES)
    )
    assert inside >= len(plan.clips) - 1


def test_render_produces_expected_duration(sample_video, pipeline, tmp_path):
    media = ffmpeg.probe(sample_video)
    plan = pipeline.plan(pipeline.analyze(media, None), PROFILE)
    out = pipeline.render(media, plan.clips, PROFILE, tmp_path / "out.mp4")
    info = ffmpeg.probe(out)
    assert (info.width, info.height) == (640, 360)
    assert info.has_audio
    assert info.duration == pytest.approx(plan.total_duration, abs=0.6)


def test_selector_never_overlaps_and_respects_budget():
    cands = [Clip(i, i + 8, score=1 - i / 100) for i in range(0, 80)]
    chosen = GreedySelector().select(cands, replace(PROFILE, buckets=1, bucket_cap_ratio=10), 90)
    assert sum(c.duration for c in chosen) <= PROFILE.target_duration
    for i, a in enumerate(chosen):
        assert all(not a.overlaps(b, PROFILE.min_gap) for b in chosen[i + 1:])


def test_short_scenes_are_merged_and_candidates_stay_inside_source():
    tl = Timeline(duration=30, step=1.0, features={"x": [0.5] * 31}, boundaries=[1, 2, 3, 15])
    clips = CandidateGenerator().generate(tl, [0.5] * 31, PROFILE)
    assert clips and all(0 <= c.start < c.end <= 30 for c in clips)


def test_missing_features_are_skipped_in_scoring():
    tl = Timeline(duration=5, step=1.0, features={"loudness": [0, 1, 2, 3, 4, 5]})
    calc = ScoreCalculator({"loudness": 1.0, "semantic": 5.0})
    assert list(calc.active_weights(tl)) == ["loudness"]
    assert len(calc.compute(tl)) == tl.bins


def test_normalize_is_robust_to_outliers_and_flat_series():
    assert robust_normalize([1.0] * 10) == [0.0] * 10
    out = robust_normalize([0.0] * 50 + [1.0] * 50 + [1000.0])
    assert max(out) == 1.0 and min(out) == 0.0


def test_hook_first_moves_best_clip_to_front():
    clips = [Clip(0, 5, 0.1), Clip(10, 15, 0.9), Clip(20, 25, 0.5)]
    assert [c.start for c in HookFirstOrder().arrange(clips)] == [10, 0, 20]


def test_default_profiles_respect_15_minute_cap():
    assert all(p.hard_max_duration <= 900 for p in DEFAULT_PROFILES)
    assert DEFAULT_PROFILES[0].with_overrides(5000).target_duration == 900
