from __future__ import annotations

import json
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from ..core import ffmpeg
from ..core.models import Clip, MediaInfo, Plan, Timeline
from ..core.profiles import ProfileRepository
from .pipeline import HighlightPipeline

# queued → analyzing → planned → rendering → done   (any → failed)
ACTIVE = {"queued", "analyzing", "rendering"}


@dataclass(slots=True)
class Job:
    id: str
    profile: str
    target_duration: float | None
    query: str | None
    status: str = "queued"
    progress: float = 0.0
    error: str | None = None
    media: MediaInfo | None = None
    plan: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["media"] = {k: v for k, v in (d["media"] or {}).items() if k != "path"} or None
        return d


class JobManager:
    """In-process job queue (one heavy job at a time) with on-disk state so restarts keep results."""

    def __init__(self, data_dir: Path, pipeline: HighlightPipeline, profiles: ProfileRepository) -> None:
        self._root = data_dir / "jobs"
        self._root.mkdir(parents=True, exist_ok=True)
        self._pipeline = pipeline
        self._profiles = profiles
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._restore()

    # ---- paths -------------------------------------------------------------------------------
    def job_dir(self, job_id: str) -> Path:
        return self._root / job_id

    def source_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "source.bin"

    def output_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "output.mp4"

    # ---- public API --------------------------------------------------------------------------
    def create(self, stream: BinaryIO, profile: str, target_duration: float | None, query: str | None) -> Job:
        self._profiles.get(profile)  # fail fast on unknown profile
        job = Job(uuid.uuid4().hex[:12], profile, target_duration, (query or "").strip() or None)
        self.job_dir(job.id).mkdir(parents=True)
        with self.source_path(job.id).open("wb") as f:
            shutil.copyfileobj(stream, f, length=1024 * 1024)
        self._save(job)
        self._pool.submit(self._run_analysis, job.id)
        return job

    def get(self, job_id: str) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise KeyError(f"Unknown job: {job_id}") from None

    def replan(self, job_id: str, profile: str | None, target_duration: float | None, query: str | None) -> Job:
        job = self._require_idle(job_id)
        if profile:
            self._profiles.get(profile)
            job.profile = profile
        job.target_duration = target_duration
        if query is not None and (query.strip() or None) != job.query:
            job.query = query.strip() or None
            self._update(job, status="queued", progress=0.0, plan=None)
            self._pool.submit(self._run_analysis, job.id)  # query changed: semantic signals must be recomputed
        else:
            self._update(job, plan=self._make_plan(job).to_dict())
        return job

    def start_render(self, job_id: str, clips: list[Clip]) -> Job:
        job = self._require_idle(job_id)
        profile = self._profiles.get(job.profile).with_overrides(job.target_duration)
        total = sum(c.duration for c in clips)
        if not clips:
            raise ValueError("클립을 하나 이상 선택하세요")
        if total > profile.hard_max_duration + 0.5:
            raise ValueError(f"총 길이가 최대 {profile.hard_max_duration / 60:.0f}분을 초과합니다")
        assert job.media is not None
        if any(c.start < 0 or c.end > job.media.duration + 0.5 or c.duration <= 0 for c in clips):
            raise ValueError("클립 구간이 영상 범위를 벗어났습니다")
        self._update(job, status="rendering", progress=0.0, error=None)
        self._pool.submit(self._run_render, job.id, clips)
        return job

    # ---- workers -----------------------------------------------------------------------------
    def _run_analysis(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            self._update(job, status="analyzing", progress=0.0)
            media = ffmpeg.probe(self.source_path(job_id))
            self._update(job, media=media)
            timeline = self._pipeline.analyze(
                media, job.query, lambda _s, p: self._update(job, progress=p)
            )
            self._timeline_path(job_id).write_text(json.dumps(timeline.to_dict()), encoding="utf-8")
            self._update(job, status="planned", progress=1.0, plan=self._make_plan(job).to_dict())
        except Exception as exc:
            self._update(job, status="failed", error=str(exc))

    def _run_render(self, job_id: str, clips: list[Clip]) -> None:
        job = self._jobs[job_id]
        try:
            profile = self._profiles.get(job.profile).with_overrides(job.target_duration)
            assert job.media is not None
            self._pipeline.render(
                job.media, clips, profile, self.output_path(job_id),
                lambda _s, p: self._update(job, progress=p),
            )
            self._update(job, status="done", progress=1.0)
        except Exception as exc:
            self._update(job, status="failed", error=str(exc))

    # ---- helpers -----------------------------------------------------------------------------
    def _make_plan(self, job: Job) -> Plan:
        timeline = Timeline.from_dict(json.loads(self._timeline_path(job.id).read_text(encoding="utf-8")))
        profile = self._profiles.get(job.profile).with_overrides(job.target_duration)
        return self._pipeline.plan(timeline, profile, job.query)

    def _timeline_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "timeline.json"

    def _require_idle(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status in ACTIVE:
            raise RuntimeError("작업이 진행 중입니다")
        if not self._timeline_path(job_id).exists():
            raise RuntimeError("분석이 완료되지 않은 작업입니다")
        return job

    def _update(self, job: Job, **changes: Any) -> None:
        with self._lock:
            for k, v in changes.items():
                setattr(job, k, v)
            self._save(job)

    def _save(self, job: Job) -> None:
        self._jobs[job.id] = job
        (self.job_dir(job.id) / "job.json").write_text(json.dumps(asdict(job)), encoding="utf-8")

    def _restore(self) -> None:
        for path in self._root.glob("*/job.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            data["media"] = MediaInfo(**data["media"]) if data.get("media") else None
            job = Job(**data)
            if job.status in ACTIVE:  # interrupted by a restart
                job.status, job.error = "failed", "서버 재시작으로 작업이 중단되었습니다"
            self._jobs[job.id] = job
