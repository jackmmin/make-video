from __future__ import annotations

import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..core.models import Clip
from ..editing.music import DEFAULT_FADE, MusicSettings, VolumeRange
from ..services.jobs import JobManager

router = APIRouter(prefix="/api")


class _ReopeningFile:
    """Read-only file stand-in that opens the file only for the duration of each read."""

    def __init__(self, path: str | Path) -> None:
        self._path = path
        self._pos = 0

    async def seek(self, pos: int) -> None:
        self._pos = pos

    async def read(self, size: int) -> bytes:
        def read_at() -> bytes:
            with open(self._path, "rb") as f:
                f.seek(self._pos)
                return f.read(size)

        chunk = await anyio.to_thread.run_sync(read_at)
        self._pos += len(chunk)
        return chunk


class MediaResponse(FileResponse):
    """FileResponse that never keeps the file open while waiting to send.

    A paused <video> (or a proxy in front of us) stops reading but keeps the connection, so the
    regular FileResponse would hold the file open indefinitely — which on Windows blocks deleting
    the job folder. Reopening per chunk keeps the file free between reads.
    """

    chunk_size = 1024 * 1024

    @asynccontextmanager
    async def _open_file(self) -> AsyncIterator[_ReopeningFile]:  # type: ignore[override]
        yield _ReopeningFile(self.path)


def jobs(request: Request) -> JobManager:
    return request.app.state.jobs


class ClipIn(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    score: float = 0.0


class PlanIn(BaseModel):
    profile: str | None = None
    target_duration: float | None = Field(default=None, gt=0)
    query: str | None = None


class RenderIn(BaseModel):
    clips: list[ClipIn]


class VolumeRangeIn(BaseModel):
    """Seconds on the finished highlight (not on the sources)."""

    start: float = Field(ge=0)
    end: float = Field(gt=0)
    volume: float = Field(ge=0, le=1)
    fade: float = Field(default=DEFAULT_FADE, ge=0, le=10)


class MusicIn(BaseModel):
    mode: Literal["replace", "mix", "duck"] = "duck"
    volume: float = Field(default=0.3, ge=0, le=1)
    ranges: list[VolumeRangeIn] = Field(default_factory=list, max_length=500)

    def settings(self) -> MusicSettings:
        return MusicSettings(self.mode, self.volume, tuple(VolumeRange(**r.model_dump()) for r in self.ranges))


def _job_or_404(manager: JobManager, job_id: str):
    try:
        return manager.get(job_id)
    except KeyError:
        raise HTTPException(404, "작업을 찾을 수 없습니다") from None


@router.get("/profiles")
def list_profiles(request: Request):
    return [p.to_dict() for p in request.app.state.profiles.all()]


@router.get("/limits")
def upload_limits(request: Request):
    s = request.app.state.settings
    return {"max_files": s.max_files, "max_file_bytes": s.max_file_bytes}


def _check_limits(request: Request, files: list[UploadFile]) -> None:
    s = request.app.state.settings
    if len(files) > s.max_files:
        raise HTTPException(400, f"영상은 한 번에 최대 {s.max_files}개까지 올릴 수 있습니다")
    _check_sizes(request, files)


def _check_sizes(request: Request, files: list[UploadFile]) -> None:
    s = request.app.state.settings
    gb = s.max_file_bytes / 1024**3
    for f in files:
        size = f.size if f.size is not None else f.file.seek(0, 2)
        f.file.seek(0)
        if size > s.max_file_bytes:
            raise HTTPException(400, f"{f.filename}: 파일 1개는 최대 {gb:g}GB까지 올릴 수 있습니다")


@router.post("/jobs", status_code=201)
def create_job(
    request: Request,
    files: list[UploadFile] = File(...),  # edited together in this order
    profile: str = Form("landscape"),
    target_duration: float = Form(..., gt=0),
    query: str | None = Form(None),
    manager: JobManager = Depends(jobs),
):
    _check_limits(request, files)
    try:
        job = manager.create([(f.filename or "", f.file) for f in files], profile, target_duration, query)
        return manager.describe(job)
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/jobs")
def list_jobs(manager: JobManager = Depends(jobs)):
    return manager.list()


@router.get("/jobs/{job_id}")
def get_job(job_id: str, manager: JobManager = Depends(jobs)):
    return manager.describe(_job_or_404(manager, job_id))


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        manager.delete(job_id)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/jobs/{job_id}/plan")
def replan(job_id: str, body: PlanIn, manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        return manager.describe(manager.replan(job_id, body.profile, body.target_duration, body.query))
    except KeyError as exc:
        raise HTTPException(400, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/jobs/{job_id}/render", status_code=202)
def render(job_id: str, body: RenderIn, manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        clips = [Clip(c.start, c.end, c.score) for c in body.clips]
        return manager.describe(manager.start_render(job_id, clips))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/jobs/{job_id}/sources/{index}")
def source(job_id: str, index: int, download: bool = False, manager: JobManager = Depends(jobs)):
    job = _job_or_404(manager, job_id)
    if not 0 <= index < len(job.names):
        raise HTTPException(404, "원본 영상을 찾을 수 없습니다")
    return MediaResponse(
        manager.source_path(job_id, index), media_type="video/mp4",
        filename=job.names[index] if download else None,  # original file name on download
    )


@router.get("/jobs/{job_id}/output")
def output(job_id: str, download: bool = False, plain: bool = False, manager: JobManager = Depends(jobs)):
    """The finished highlight; ``plain`` gives the render without music (used by the music preview)."""
    job = _job_or_404(manager, job_id)
    path = manager.base_path(job_id) if plain else manager.output_file(job_id)
    if plain and not path.exists():  # rendered before music support: that output has no music
        path = manager.output_file(job_id)
    if job.status not in ("done", "mixing") or not path.exists():
        raise HTTPException(404, "아직 렌더링된 결과가 없습니다")
    return MediaResponse(path, media_type="video/mp4", filename="highlight.mp4" if download else None)


# ---- background music (times are on the finished highlight) --------------------------------------
@router.put("/jobs/{job_id}/music")
def upload_music(
    request: Request, job_id: str, file: UploadFile = File(...), manager: JobManager = Depends(jobs),
):
    _job_or_404(manager, job_id)
    _check_sizes(request, [file])
    try:
        return manager.describe(manager.set_music(job_id, file.filename or "", file.file))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.delete("/jobs/{job_id}/music")
def delete_music(job_id: str, manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        return manager.describe(manager.clear_music(job_id))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/jobs/{job_id}/music")
def music_file(job_id: str, manager: JobManager = Depends(jobs)):
    """The uploaded music, for the in-browser preview."""
    job = _job_or_404(manager, job_id)
    path = manager.music_path(job_id)
    if not job.music_name or not path.exists():
        raise HTTPException(404, "음악 파일이 없습니다")
    media_type = mimetypes.guess_type(job.music_name)[0] or "application/octet-stream"
    return MediaResponse(path, media_type=media_type)


@router.post("/jobs/{job_id}/music/apply", status_code=202)
def apply_music(job_id: str, body: MusicIn, manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        return manager.describe(manager.apply_music(job_id, body.settings()))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/jobs/{job_id}/waveform")
def waveform(job_id: str, track: Literal["base", "music"] = "base", manager: JobManager = Depends(jobs)):
    _job_or_404(manager, job_id)
    try:
        return manager.waveform(job_id, track)
    except RuntimeError as exc:
        raise HTTPException(404, str(exc)) from None
