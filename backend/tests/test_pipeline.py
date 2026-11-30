from dataclasses import replace

import pytest

from app.analysis.analyzer import TimelineAnalyzer, build_extractors
from app.core import ffmpeg
from app.core.models import Clip, Timeline, resolve_clips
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
    name="t", label="t", target_duration=18, clip_min=3, clip_max=8,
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




def test_presets_are_aspect_ratios_without_duration_cap():
    by_name = {p.name: p for p in DEFAULT_PROFILES}
    assert {p.label for p in DEFAULT_PROFILES} == {"16:9", "9:16"}
    assert (by_name["landscape"].width, by_name["landscape"].height) == (1920, 1080)
    assert (by_name["portrait"].width, by_name["portrait"].height) == (1080, 1920)
    assert by_name["landscape"].with_overrides(5000).target_duration == 5000  # no upper cap


def test_short_source_keeps_only_useful_parts(sample_video, pipeline):
    """Target (120 s) is longer than the 60 s source: quiet parts must still be cut, not used as filler."""
    plan = pipeline.plan(pipeline.analyze(ffmpeg.probe(sample_video), None), replace(PROFILE, target_duration=120))
    assert 0 < plan.total_duration <= 30
    for c in plan.clips:
        assert any(a - 2 <= (c.start + c.end) / 2 <= b + 2 for a, b in LOUD_RANGES)
    assert any("짧게 편집" in w for w in plan.warnings)


def test_selector_drops_candidates_below_quality_floor():
    cands = [Clip(0, 8, 0.9), Clip(20, 28, 0.1), Clip(40, 48, 0.29)]
    chosen = GreedySelector().select(cands, replace(PROFILE, target_duration=100, buckets=1), 60)
    assert [c.start for c in chosen] == [0]


def test_concat_joins_sources_and_clips_never_cross_junction():
    a = Timeline(duration=10.5, step=1.0, features={"x": [1.0] * 11}, boundaries=[4])
    b = Timeline(duration=8, step=1.0, features={"x": [2.0] * 8, "y": [1.0] * 8})
    tl = Timeline.concat([a, b], ["a.mp4", "b.mp4"])
    assert tl.duration == 18.5 and tl.junctions == [10.5]
    assert tl.features["x"][9] == 1.0 and tl.features["x"][12] == 2.0
    assert tl.features["y"][3] == 0.0 and tl.features["y"][15] == 1.0  # missing in a → 0
    clips = CandidateGenerator().generate(tl, [0.5] * tl.bins, replace(PROFILE, clip_max=20))
    assert clips and all(c.end <= 10.5 or c.start >= 10.5 for c in clips)
    assert any(c.start >= 10.5 for c in clips)


def test_resolve_clips_maps_and_splits_across_sources():
    segs = resolve_clips([Clip(2, 5), Clip(8, 14)], [10, 10])
    assert [(s.source, s.start, s.end) for s in segs] == [(0, 2, 5), (0, 8, 10), (1, 0, 4)]


def test_render_two_sources_portrait_with_blur(sample_video, pipeline, tmp_path):
    media = ffmpeg.probe(sample_video)
    portrait = replace(PROFILE, width=360, height=640)
    clips = [Clip(55, 58), Clip(60, 64)]  # end of first file, start of second
    out = pipeline.render([media, media], clips, portrait, tmp_path / "v.mp4")
    info = ffmpeg.probe(out)
    assert (info.width, info.height) == (360, 640)
    assert info.duration == pytest.approx(7, abs=0.6)