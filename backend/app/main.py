from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .analysis.analyzer import TimelineAnalyzer, build_extractors
from .api.routes import router
from .core.profiles import ProfileRepository
from .core.settings import Settings
from .editing.renderer import HighlightRenderer
from .services.jobs import JobManager
from .services.pipeline import HighlightPipeline

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    profiles = ProfileRepository(settings.profiles_dir)
    pipeline = HighlightPipeline(
        TimelineAnalyzer(build_extractors(settings), settings.analysis_step),
        HighlightRenderer(settings),
    )
    app = FastAPI(title="Highlight Studio")
    app.state.settings = settings
    app.state.profiles = profiles
    app.state.jobs = JobManager(settings.data_dir, pipeline, profiles)
    app.include_router(router)
    if FRONTEND_DIST.is_dir():  # production: one process serves API + built UI
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="ui")
    return app


app = create_app()
