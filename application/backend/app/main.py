"""FastAPI application entry point: ``uvicorn app.main:app`` from the backend folder."""
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import analysis, events, runs, system
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import init_db
from app.services.runs import fail_interrupted_runs


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    init_db()
    fail_interrupted_runs()
    # Build the full-log chart in the background; startup does not wait for it.
    threading.Thread(target=events.warm_score_cache, name="warm-score-cache", daemon=True).start()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=settings.cors_origins,
            allow_methods=["*"], allow_headers=["*"])
    for module in (system, runs, events, analysis):
        app.include_router(module.router, prefix=settings.api_prefix)
    _mount_dashboard(app, settings)
    return app


def _mount_dashboard(app: FastAPI, settings) -> None:
    """Serve the built React dashboard from the same origin as the API.

    Only active when ``frontend/dist`` exists (``npm run build``). Unknown
    non-API paths fall back to ``index.html`` so client-side routes work on
    reload. In development the Vite dev server is used instead.
    """
    dist = settings.frontend_dist
    index = dist / "index.html"
    if not index.is_file():
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def dashboard(path: str):
        if path.startswith(settings.api_prefix.strip("/")):
            raise HTTPException(status_code=404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)


app = create_app()
