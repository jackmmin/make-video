from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from ..core import ffmpeg
from ..core.models import Clip, MediaInfo, Plan, Timeline, source_offsets
from ..core.profiles import ProfileRepository
from .pipeline import HighlightPipeline

# queued → analyzing → planned → rendering → done   (any → failed)
ACTIVE = {"queued", "analyzing", "rendering"}
TRASH_PREFIX = ".deleted-"  # job folders being removed; leftovers are cleaned up on start
PENDING_SUFFIX = ".pending"  # marker file: "<TRASH_PREFIX><id>.pending" = job deleted, folder still locked


@dataclass(slots=True)
class Job:
    id: str
    profile: str
    target_duration: float
    query: str | None
    names: list[str] = field(default_factory=list)  # original file names, in edit order
    status: str = "queued"
    progress: float = 0.0
    error: str | None = None
    media: list[MediaInfo] = field(default_factory=list)  # one per source, same order as names
    plan: dict[str, Any] | None = None
    created_at: float = 0.0  # unix seconds

    @property
    def total_duration(self) -> float:
        return sum(m.duration for m in self.media)

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        del d["media"]
        offsets = source_offsets([m.duration for m in self.media])
        d["sources"] = [
            {"name": name, "offset": off, "duration": m.duration, "width": m.width,
             "height": m.height, "has_audio": m.has_audio}
            for name, m, off in zip(self.names, self.media, offsets)
        ]
        d["total_duration"] = self.total_duration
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
        self._pending: list[str] = []  # job ids submitted to the worker but not started yet (FIFO)
        self._running: str | None = None
        self._restore()

    # ---- paths -------------------------------------------------------------------------------
    def job_dir(self, job_id: str) -> Path:
        return self._root / job_id

    def source_path(self, job_id: str, index: int) -> Path:
        return self.job_dir(job_id) / "sources" / f"{index:03d}.bin"

    def output_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "output.mp4"

    # ---- public API --------------------------------------------------------------------------
    def create(
        self, files: list[tuple[str, BinaryIO]], profile: str, target_duration: float, query: str | None,
    ) -> Job:
        """``files`` are (name, stream) pairs in the order they are edited together."""
        if not files:
            raise ValueError("영상을 하나 이상 업로드하세요")
        self._profiles.get(profile)  # fail fast on unknown profile
        job = Job(
            uuid.uuid4().hex[:12], profile, target_duration, (query or "").strip() or None,
            names=[name or f"영상 {i + 1}" for i, (name, _) in enumerate(files)], created_at=time.time(),
        )
        (self.job_dir(job.id) / "sources").mkdir(parents=True)
        for i, (_, stream) in enumerate(files):
            with self.source_path(job.id, i).open("wb") as f:
                shutil.copyfileobj(stream, f, length=1024 * 1024)
        self._save(job)
        self._submit(self._run_analysis, job.id)
        return job

    def describe(self, job: Job, with_plan: bool = True) -> dict[str, Any]:
        """Public view of a job, plus ``queue_ahead``: how many jobs run before it (None if not waiting)."""
        d = job.public()
        with self._lock:
            if job.id in self._pending:
                d["queue_ahead"] = self._pending.index(job.id) + (1 if self._running else 0)
            else:
                d["queue_ahead"] = None
        if not with_plan:
            del d["plan"]
        return d

    def list(self) -> list[dict[str, Any]]:
        """All jobs, newest first, without the (large) plan."""
        jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
        return [self.describe(j, with_plan=False) for j in jobs]

    def get(self, job_id: str) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise KeyError(f"Unknown job: {job_id}") from None

    # deleting waits this long for open files (e.g. a <video> stream the browser just dropped) to close,
    # then finishes in the background so the user never has to retry
    rename_retries = 12
    rename_retry_s = 0.25
    deferred_retry_s = 2.0

    def delete(self, job_id: str) -> None:
        """Remove a finished job and every file it produced (sources, analysis, output).

        On Windows a folder cannot be renamed or fully removed while a file in it is open — typically
        the source video still being streamed to a paused player. The job disappears immediately
        either way; if its files stay locked, a marker records the deletion and the folder is removed
        in the background once they are released (or on the next start).
        """
        job = self.get(job_id)
        with self._lock:
            if job.status in ACTIVE or job_id in self._pending or job_id == self._running:
                raise RuntimeError("진행 중인 작업은 삭제할 수 없습니다")
            del self._jobs[job_id]
        folder = self.job_dir(job_id)
        trash = self._root / f"{TRASH_PREFIX}{job_id}"
        for attempt in range(self.rename_retries):
            try:
                folder.rename(trash)  # atomic: the job is either fully kept or fully gone
            except OSError:
                if attempt + 1 < self.rename_retries:
                    time.sleep(self.rename_retry_s)
                continue
            shutil.rmtree(trash, ignore_errors=True)
            return
        marker = self._root / f"{TRASH_PREFIX}{job_id}{PENDING_SUFFIX}"
        marker.touch()
        if not self._try_remove(folder, marker):
            threading.Thread(target=self._remove_later, args=(folder, marker), daemon=True).start()

    def _try_remove(self, folder: Path, marker: Path) -> bool:
        """Delete what can be deleted now; drop the marker once the folder is completely gone."""
        shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            return False
        marker.unlink(missing_ok=True)
        return True

    def _remove_later(self, folder: Path, marker: Path) -> None:
        while not self._try_remove(folder, marker):
            time.sleep(self.deferred_retry_s)

    def replan(
        self, job_id: str, profile: str | None, target_duration: float | None, query: str | None,
    ) -> Job:
        job = self._require_idle(job_id)
        if profile:
            self._profiles.get(profile)
            job.profile = profile
        if target_duration is not None:
            job.target_duration = target_duration
        if query is not None and (query.strip() or None) != job.query:
            job.query = query.strip() or None
            self._update(job, status="queued", progress=0.0, plan=None)
            self._submit(self._run_analysis, job.id)  # query changed: semantic signals must be recomputed
        else:
            self._update(job, plan=self._make_plan(job).to_dict())
        return job

    def start_render(self, job_id: str, clips: list[Clip]) -> Job:
        job = self._require_idle(job_id)
        if not clips:
            raise ValueError("클립을 하나 이상 선택하세요")
        if any(c.start < 0 or c.end > job.total_duration + 0.5 or c.duration <= 0 for c in clips):
            raise ValueError("클립 구간이 영상 범위를 벗어났습니다")
        self._update(job, status="rendering", progress=0.0, error=None)
        self._submit(self._run_render, job.id, clips)
        return job

    # ---- workers -----------------------------------------------------------------------------
    def _submit(self, fn: Any, job_id: str, *args: Any) -> None:
        """Queue work on the single worker while tracking the wait order for ``queue_ahead``."""
        with self._lock:
            self._pending.append(job_id)

        def run() -> None:
            with self._lock:
                if job_id in self._pending:
                    self._pending.remove(job_id)
                self._running = job_id
            try:
                fn(job_id, *args)
            finally:
                with self._lock:
                    self._running = None

        self._pool.submit(run)

    def _run_analysis(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            self._update(job, status="analyzing", progress=0.0)
            if not job.media:
                media = [ffmpeg.probe(self.source_path(job_id, i)) for i in range(len(job.names))]
                self._update(job, media=media)
            timeline = self._pipeline.analyze(
                job.media, job.query, lambda _s, p: self._update(job, progress=p), labels=job.names,
            )
            self._timeline_path(job_id).write_text(json.dumps(timeline.to_dict()), encoding="utf-8")
            self._update(job, status="planned", progress=1.0, plan=self._make_plan(job).to_dict())
        except Exception as exc:
            self._update(job, status="failed", error=str(exc))

    def _run_render(self, job_id: str, clips: list[Clip]) -> None:
        job = self._jobs[job_id]
        try:
            profile = self._profiles.get(job.profile).with_overrides(job.target_duration)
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
            if self._jobs.get(job.id) is not job:
                return  # deleted meanwhile: don't bring it back
            for k, v in changes.items():
                setattr(job, k, v)
            self._save(job)

    def _save(self, job: Job) -> None:
        self._jobs[job.id] = job
        (self.job_dir(job.id) / "job.json").write_text(json.dumps(asdict(job)), encoding="utf-8")

    def _restore(self) -> None:
        deleted: set[str] = set()
        for marker in self._root.glob(f"{TRASH_PREFIX}*{PENDING_SUFFIX}"):
            job_id = marker.name[len(TRASH_PREFIX):-len(PENDING_SUFFIX)]
            deleted.add(job_id)
            if not self._try_remove(self.job_dir(job_id), marker):
                threading.Thread(target=self._remove_later, args=(self.job_dir(job_id), marker), daemon=True).start()
        for leftover in self._root.glob(f"{TRASH_PREFIX}*"):
            if leftover.is_dir():
                shutil.rmtree(leftover, ignore_errors=True)
        for path in self._root.glob("*/job.json"):
            if path.parent.name in deleted:
                continue  # deleted but its folder is still locked
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data.get("media"), list) or "names" not in data:
                continue  # job saved by the old single-video version: not loadable any more
            data["media"] = [MediaInfo(**m) for m in data["media"]]
            data.setdefault("created_at", path.stat().st_mtime)  # jobs saved before created_at existed
            job = Job(**data)
            if job.status in ACTIVE:  # interrupted by a restart
                job.status, job.error = "failed", "서버 재시작으로 작업이 중단되었습니다"
            self._jobs[job.id] = job
