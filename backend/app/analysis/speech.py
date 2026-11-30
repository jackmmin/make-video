from __future__ import annotations

import re

from ..core.models import TranscriptSegment
from .base import AnalysisContext, ExtractionResult, SignalExtractor, register_extractor

_TOKEN = re.compile(r"\w+", re.UNICODE)


@register_extractor
class SpeechExtractor(SignalExtractor):
    """faster-whisper transcription (optional). Emits speech coverage and query-keyword hits."""

    name = "speech"
    required_modules = ("faster_whisper",)

    def extract(self, ctx: AnalysisContext) -> ExtractionResult:
        if not ctx.media.has_audio:
            return ExtractionResult()
        from faster_whisper import WhisperModel  # lazy: heavy import

        model = WhisperModel(self.settings.whisper_model, compute_type="auto")
        segments, _ = model.transcribe(ctx.media.path, vad_filter=True)
        transcript = [TranscriptSegment(s.start, s.end, s.text.strip()) for s in segments]

        speech = [0.0] * ctx.bins
        keyword = [0.0] * ctx.bins
        terms = {t.lower() for t in _TOKEN.findall(ctx.query or "")}
        for seg in transcript:
            hit = bool(terms) and bool(terms & {t.lower() for t in _TOKEN.findall(seg.text)})
            for i in range(int(seg.start / ctx.step), min(ctx.bins, int(seg.end / ctx.step) + 1)):
                speech[i] = 1.0
                if hit:
                    keyword[i] = 1.0

        features = {"speech": speech}
        if terms:
            features["keyword"] = keyword
        return ExtractionResult(features=features, transcript=transcript)
