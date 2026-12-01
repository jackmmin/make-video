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
from ..editing.music import MusicSettings
from .pipeline import HighlightPipeline, _fmt

# queued → analyzing → planned → rendering → done ⇄ mixing   (any → failed)
ACTIVE = {"queued", "analyzing", "rendering", "mixing"}
WAVEFORM_TRACKS = ("base", "music")  # base = the highlight's own sound (without music)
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
    output_duration: float | None = None  # length of the rendered highlight
    music_name: str | None = None  # uploaded music file (original name); None = no music
    music: dict[str, Any] | None = None  # MusicSettings last applied (kept when the music file changes)
    music_applied: bool = True  # False while the uploaded music is not yet mixed into the output
    music_warning: str | None = None  # e.g. the highlight length changed under the volume ranges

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
        """The highlight with music mixed in (absent when there is no music)."""
        return self.job_dir(job_id) / "output.mp4"

    def base_path(self, job_id: str) -> Path:
        """The rendered highlight without music: the input for every music mix."""
        return self.job_dir(job_id) / "base.mp4"

    def music_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "music.bin"

    def output_file(self, job_id: str) -> Path:
        """What the player and download get: the music mix if there is one, else the plain render."""
        out = self.output_path(job_id)
        return out if out.exists() else self.base_path(job_id)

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
        out = self.output_file(job.id)
        # changes whenever the served video is replaced (render / music mix): lets the player drop its cache
        d["output_rev"] = out.stat().st_mtime_ns if job.status in ("done", "mixing") and out.exists() else None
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

    # ---- music -------------------------------------------------------------------------------
    def set_music(self, job_id: str, name: str, stream: BinaryIO) -> Job:
        """Store (or replace) the music file. It is mixed in only by ``apply_music``."""
        job = self._require_rendered(job_id)
        upload = self.job_dir(job_id) / "music.upload"
        with upload.open("wb") as f:
            shutil.copyfileobj(stream, f, length=1024 * 1024)
        try:
            ffmpeg.probe_audio(upload)
        except ffmpeg.FFmpegError:
            upload.unlink(missing_ok=True)
            raise ValueError("소리가 들어 있는 음악 파일이 아닙니다") from None
        self._retry(lambda: upload.replace(self.music_path(job_id)))
        self._waveform_cache(job_id, "music").unlink(missing_ok=True)
        self._update(job, music_name=name or "음악", music_applied=False, error=None)
        return job

    def clear_music(self, job_id: str) -> Job:
        """Remove the music: the output goes back to the plain render right away."""
        job = self._require_rendered(job_id)
        self._ensure_base(job)
        self._retry(lambda: self.output_path(job_id).unlink(missing_ok=True))
        self._retry(lambda: self.music_path(job_id).unlink(missing_ok=True))
        self._waveform_cache(job_id, "music").unlink(missing_ok=True)
        self._update(job, music_name=None, music_applied=True, music_warning=None, error=None)
        return job

    def apply_music(self, job_id: str, settings: MusicSettings) -> Job:
        """Mix the uploaded music into the rendered highlight (in the background, takes seconds)."""
        job = self._require_rendered(job_id)
        if not self.music_path(job_id).exists():
            raise ValueError("먼저 음악 파일을 올리세요")
        self._ensure_base(job)
        assert job.output_duration is not None
        settings = settings.validate(job.output_duration)
        self._update(job, status="mixing", progress=0.0, error=None, music=settings.to_dict())
        self._submit(self._run_mix, job.id)
        return job

    def waveform(self, job_id: str, track: str) -> dict[str, Any]:
        """Peaks for drawing: ``base`` = the highlight's own sound, ``music`` = the uploaded music."""
        if track not in WAVEFORM_TRACKS:
            raise ValueError(f"알 수 없는 트랙입니다: {track}")
        job = self.get(job_id)
        if track == "music":
            source = self.music_path(job_id)
            if not source.exists():
                raise RuntimeError("음악 파일이 없습니다")
        else:
            if job.status not in ("done", "mixing"):
                raise RuntimeError("아직 렌더링된 결과가 없습니다")
            if job.status == "done":
                self._ensure_base(job)
            source = self.base_path(job_id)
        cache = self._waveform_cache(job_id, track)
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        data = ffmpeg.waveform_peaks(source)
        if track == "music":  # the mix normalises music to -16 LUFS: the preview applies the same gain
            lufs = ffmpeg.integrated_loudness(source)
            data["gain_db"] = round(-16 - lufs, 2) if lufs is not None else 0.0
        cache.write_text(json.dumps(data), encoding="utf-8")
        return data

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
            base = self._pipeline.render(
                job.media, clips, profile, self.base_path(job_id),
                lambda _s, p: self._update(job, progress=p),
            )
            previous = job.output_duration
            self._waveform_cache(job_id, "base").unlink(missing_ok=True)
            self._update(job, output_duration=ffmpeg.probe(base).duration)
            error = self._remix_after_render(job, previous)
            self._update(job, status="done", progress=1.0, error=error)
        except Exception as exc:
            self._update(job, status="failed", error=str(exc))

    def _remix_after_render(self, job: Job, previous: float | None) -> str | None:
        """Re-apply the saved music to a new render; ranges past the new end are cut off.
        Returns an error message if only the music step failed (the render itself is kept)."""
        if not (job.music_name and job.music and self.music_path(job.id).exists()):
            self._retry(lambda: self.output_path(job.id).unlink(missing_ok=True))  # no music: plain render
            return None
        assert job.output_duration is not None
        duration = job.output_duration
        saved = MusicSettings.from_dict(job.music)
        settings, cut = saved.fitted(duration)
        warning = None
        if saved.ranges and previous is not None and abs(previous - duration) > 0.05:
            warning = (f"완성본 길이가 {_fmt(previous)}에서 {_fmt(duration)}(으)로 바뀌었습니다. "
                       "음악 볼륨 구간 위치를 확인하세요")
            if cut:
                warning += " (완성본 끝을 넘은 구간은 잘라냈습니다)"
        self._update(job, music=settings.to_dict(), music_warning=warning)
        try:
            self._mix(job, settings)
        except Exception as exc:
            self._retry(lambda: self.output_path(job.id).unlink(missing_ok=True))
            self._update(job, music_applied=False)
            return f"음악 적용 실패: {exc}"
        self._update(job, music_applied=True)
        return None

    def _run_mix(self, job_id: str) -> None:
        job = self._jobs[job_id]
        try:
            assert job.music is not None
            self._mix(job, MusicSettings.from_dict(job.music))
            self._update(job, status="done", progress=1.0, music_applied=True, music_warning=None)
        except Exception as exc:  # the rendered highlight is still fine: stay done, report the music error
            self._update(job, status="done", progress=1.0, error=f"음악 적용 실패: {exc}")

    def _mix(self, job: Job, settings: MusicSettings) -> None:
        """Mix into a temp file, then swap it in so the player never sees a half-written output."""
        temp = self.job_dir(job.id) / "output.mixing.mp4"
        try:
            self._pipeline.mix_music(self.base_path(job.id), self.music_path(job.id), settings, temp)
            self._retry(lambda: temp.replace(self.output_path(job.id)))
        finally:
            temp.unlink(missing_ok=True)

    # ---- helpers -----------------------------------------------------------------------------
    def _make_plan(self, job: Job) -> Plan:
        timeline = Timeline.from_dict(json.loads(self._timeline_path(job.id).read_text(encoding="utf-8")))
        profile = self._profiles.get(job.profile).with_overrides(job.target_duration)
        return self._pipeline.plan(timeline, profile, job.query)

    def _timeline_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "timeline.json"

    def _require_rendered(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status in ACTIVE:
            raise RuntimeError("작업이 진행 중입니다")
        if job.status != "done" or not (self.base_path(job_id).exists() or self.output_path(job_id).exists()):
            raise RuntimeError("먼저 렌더링을 완료하세요")
        return job

    def _ensure_base(self, job: Job) -> None:
        """Jobs rendered before music support only have output.mp4 (no music in it): use it as the base."""
        base = self.base_path(job.id)
        if not base.exists():
            shutil.copyfile(self.output_path(job.id), base)
        if job.output_duration is None:
            self._update(job, output_duration=ffmpeg.probe(base).duration)

    def _waveform_cache(self, job_id: str, track: str) -> Path:
        return self.job_dir(job_id) / f"waveform_{track}.json"

    def _retry(self, action: Any) -> None:
        """Run a rename/unlink, retrying while Windows reports the file busy (a player reading it)."""
        for attempt in range(self.rename_retries):
            try:
                action()
                return
            except OSError:
                if attempt + 1 == self.rename_retries:
                    raise
                time.sleep(self.rename_retry_s)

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
            if job.status == "mixing":  # the render itself is intact; only the music step stopped
                job.status, job.error = "done", "서버 재시작으로 음악 적용이 중단되었습니다"
            elif job.status in ACTIVE:  # interrupted by a restart
                job.status, job.error = "failed", "서버 재시작으로 작업이 중단되었습니다"
            self._jobs[job.id] = job
