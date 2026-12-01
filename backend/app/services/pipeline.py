from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from ..analysis.analyzer import TimelineAnalyzer
from ..core.models import Clip, MediaInfo, Plan, Timeline
from ..core.profiles import EditProfile
from ..editing.candidates import CandidateGenerator
from ..editing.music import MusicMixer, MusicSettings
from ..editing.ordering import get_order_strategy
from ..editing.renderer import HighlightRenderer
from ..editing.scoring import ScoreCalculator
from ..editing.selector import GreedySelector

ProgressCallback = Callable[[str, float], None]
_QUERY_FEATURES = {"semantic", "keyword"}


def _fmt(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}분 {s}초" if m else f"{s}초"


class HighlightPipeline:
    """Facade over analyze → plan → render → (music). Planning is cheap and reruns on a cached Timeline."""

    def __init__(
        self,
        analyzer: TimelineAnalyzer,
        renderer: HighlightRenderer,
        generator: CandidateGenerator | None = None,
        selector: GreedySelector | None = None,
        mixer: MusicMixer | None = None,
    ) -> None:
        self._analyzer = analyzer
        self._renderer = renderer
        self._generator = generator or CandidateGenerator()
        self._selector = selector or GreedySelector()
        self._mixer = mixer or MusicMixer()

    def analyze(
        self, media: MediaInfo | Sequence[MediaInfo], query: str | None,
        progress: ProgressCallback | None = None, labels: Sequence[str] | None = None,
    ) -> Timeline:
        """Analyze each source, then join them into one virtual timeline (upload order)."""
        medias = [media] if isinstance(media, MediaInfo) else list(media)
        report = progress or (lambda *_: None)
        total = sum(m.duration for m in medias) or 1.0
        parts: list[Timeline] = []
        done = 0.0
        for m in medias:
            base, share = done, m.duration / total
            parts.append(self._analyzer.analyze(m, query, lambda s, p: report(s, base + p * share)))
            done += share
        return Timeline.concat(parts, list(labels) if labels else None)

    def plan(self, timeline: Timeline, profile: EditProfile, query: str | None = None) -> Plan:
        calculator = ScoreCalculator(profile.weights)
        scores = calculator.compute(timeline)
        candidates = self._generator.generate(timeline, scores, profile)
        chosen = self._selector.select(candidates, profile, timeline.duration)
        ordered = get_order_strategy(profile.order).arrange(chosen)

        warnings = list(timeline.warnings)
        if query and not (_QUERY_FEATURES & calculator.active_weights(timeline).keys()):
            warnings.append("검색 조건은 faster-whisper 또는 CLIP 플러그인이 설치되어야 반영됩니다 (현재 무시됨)")
        total = sum(c.duration for c in ordered)
        if not ordered:
            warnings.append("쓸만한 장면을 찾지 못했습니다")
        elif profile.target_duration - total > profile.clip_min:
            warnings.append(
                f"쓸만한 장면이 {_fmt(total)} 분량이라 목표({_fmt(profile.target_duration)})보다 짧게 편집했습니다"
            )
        return Plan(profile=profile.name, clips=ordered, warnings=warnings)

    def render(
        self, media: MediaInfo | Sequence[MediaInfo], clips: Sequence[Clip], profile: EditProfile, output: Path,
        progress: ProgressCallback | None = None,
    ) -> Path:
        medias = [media] if isinstance(media, MediaInfo) else list(media)
        return self._renderer.render(medias, clips, profile, output, progress)

    def mix_music(self, base: Path, music: Path, settings: MusicSettings, output: Path) -> Path:
        """Lay music under an already rendered highlight (video stream-copied, only audio re-encoded)."""
        return self._mixer.mix(base, music, settings, output)
