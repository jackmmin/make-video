from __future__ import annotations

import subprocess

from .base import AnalysisContext, ExtractionResult, SignalExtractor, register_extractor

_SIZE = 224
_FRAME_BYTES = _SIZE * _SIZE * 3
_CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
_CLIP_STD = (0.26862954, 0.26130258, 0.27577711)


@register_extractor
class SemanticExtractor(SignalExtractor):
    """CLIP text-to-frame similarity (optional). Only runs when the user supplies a query."""

    name = "semantic"
    required_modules = ("torch", "transformers", "numpy")
    BATCH = 64

    def extract(self, ctx: AnalysisContext) -> ExtractionResult:
        if not ctx.query:
            return ExtractionResult()
        import numpy as np
        import torch
        from transformers import CLIPModel, CLIPTokenizer

        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = CLIPModel.from_pretrained(self.settings.clip_model).to(device).eval()
        tokenizer = CLIPTokenizer.from_pretrained(self.settings.clip_model)
        mean = torch.tensor(_CLIP_MEAN, device=device).view(1, 3, 1, 1)
        std = torch.tensor(_CLIP_STD, device=device).view(1, 3, 1, 1)

        with torch.inference_mode():
            text = model.get_text_features(**tokenizer([ctx.query], padding=True, return_tensors="pt").to(device))
            text = text / text.norm(dim=-1, keepdim=True)

            sims: list[float] = []
            for batch in self._frame_batches(ctx, np):
                x = torch.from_numpy(batch).to(device).permute(0, 3, 1, 2).float() / 255.0
                feats = model.get_image_features(pixel_values=(x - mean) / std)
                feats = feats / feats.norm(dim=-1, keepdim=True)
                sims.extend((feats @ text.T).squeeze(-1).tolist())

        series = (sims + [0.0] * ctx.bins)[: ctx.bins]
        return ExtractionResult(features={"semantic": series})

    def _frame_batches(self, ctx: AnalysisContext, np):
        """Stream one 224x224 RGB frame per bin from ffmpeg; never holds the whole video in memory."""
        cmd = [
            "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", ctx.media.path,
            "-an", "-vf", f"fps=1/{ctx.step},scale={_SIZE}:{_SIZE}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        assert proc.stdout is not None
        try:
            while chunk := proc.stdout.read(_FRAME_BYTES * self.BATCH):
                usable = len(chunk) // _FRAME_BYTES * _FRAME_BYTES
                if usable:
                    yield np.frombuffer(chunk[:usable], dtype=np.uint8).reshape(-1, _SIZE, _SIZE, 3).copy()
        finally:
            proc.stdout.close()
            proc.wait()
