from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from ..analysis.analyzer import TimelineAnalyzer
from ..core.models import Clip, MediaInfo, Plan, Timeline
from ..core.profiles import EditProfile
from ..editing.candidates import CandidateGenerator
from ..editing.ordering import get_order_strategy
from ..editing.renderer import HighlightRenderer
from ..editing.scoring import ScoreCalculator
from ..editing.selector import GreedySelector

ProgressCallback = Callable[[str, float], None]
_QUERY_FEATURES = {"semantic", "keyword"}


class HighlightPipeline:
    """Facade over analyze → plan → render. Planning is cheap and reruns on a cached Timeline."""

    def __init__(
        self,
        analyzer: TimelineAnalyzer,
        renderer: HighlightRenderer,
        generator: CandidateGenerator | None = None,
        selector: GreedySelector | None = None,
    ) -> None:
        self._analyzer = analyzer
        self._renderer = renderer
        self._generator = generator or CandidateGenerator()
        self._selector = selector or GreedySelector()

    def analyze(self, media: MediaInfo, query: str | None, progress: ProgressCallback | None = None) -> Timeline:
        return self._analyzer.analyze(media, query, progress)

    def plan(self, timeline: Timeline, profile: EditProfile, query: str | None = None) -> Plan:
        calculator = ScoreCalculator(profile.weights)
        scores = calculator.compute(timeline)
        candidates = self._generator.generate(timeline, scores, profile)
        chosen = self._selector.select(candidates, profile, timeline.duration)
        ordered = get_order_strategy(profile.order).arrange(chosen)

        warnings = list(timeline.warnings)
        if query and not (_QUERY_FEATURES & calculator.active_weights(timeline).keys()):
            warnings.append("검색 조건은 faster-whisper 또는 CLIP 플러그인이 설치되어야 반영됩니다 (현재 무시됨)")
        if not ordered:
            warnings.append("조건에 맞는 장면을 찾지 못했습니다")
        return Plan(profile=profile.name, clips=ordered, warnings=warnings)

    def render(
        self, media: MediaInfo, clips: Sequence[Clip], profile: EditProfile, output: Path,
        progress: ProgressCallback | None = None,
    ) -> Path:
        return self._renderer.render(media, clips, profile, output, progress)
