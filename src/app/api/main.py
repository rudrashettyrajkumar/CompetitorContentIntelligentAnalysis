"""FastAPI application factory (EPIC-07): full API surface + React SPA static serving."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.errors import install_error_handlers
from app.api.limits import ApiLimits
from app.config.settings import PROJECT_ROOT, get_settings
from app.core.logging import configure_logging, get_logger
from app.db.engine import build_engine, build_session_factory, init_db
from app.db.repos import RunRepo

log = get_logger(__name__)

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = build_engine(settings.database_url)
    init_db(engine)
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    with app.state.session_factory.begin() as session:
        interrupted = RunRepo(session).fail_interrupted()  # else they block new runs forever
    if interrupted:
        log.warning("interrupted_runs_failed", count=interrupted)
    app.state.scheduler = None
    if getattr(settings, "scheduler_enabled", True):
        try:
            from app.scheduler.service import SchedulerService

            svc = SchedulerService(app.state.session_factory)
            svc.start()
            app.state.scheduler = svc
        except Exception as exc:  # noqa: BLE001 — a scheduler failure must not block the API
            log.warning("scheduler_start_failed", error=str(exc))
    # Never the URL itself: it can carry a password.
    log.info(
        "app_started",
        database=engine.dialect.name,
        fake_llm=settings.llm_fake_mode,
        sign_in_available=settings.admin_token is not None,
    )
    try:
        yield
    finally:
        scheduler = getattr(app.state, "scheduler", None)
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Competitor & Content Intelligence", version=__version__, lifespan=lifespan)

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    from app.api import auth
    from app.api.routers import competitors, exports, results, runs

    for module in (auth, competitors, runs, results, exports):
        app.include_router(module.router)

    try:  # EPIC-08 adds the schedule router; tolerate its absence
        from app.api.routers import schedule

        app.include_router(schedule.router)
    except ImportError:  # pragma: no cover
        pass

    app.add_middleware(ApiLimits)
    install_error_handlers(app)
    _mount_frontend(app)
    return app


def _safe_static_file(root: Path, requested: str) -> Path | None:
    """The file under ``root`` that ``requested`` names, or ``None`` if there is none.

    ``requested`` arrives percent-decoded, so it may hold ``..``, backslashes, a drive
    letter or NUL. Resolving first and then checking containment covers all of them, and
    symlinks that point outside ``root``.
    """
    base = root.resolve()
    try:
        candidate = (base / requested).resolve()
        if candidate.is_relative_to(base) and candidate.is_file():
            return candidate
    except (OSError, ValueError):  # NUL byte, over-long or otherwise unusable path
        pass
    return None


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built SPA at / with a history-API fallback. No-op if not built."""
    dist = FRONTEND_DIST
    if not dist.exists():  # dev: frontend runs on Vite with a proxy to :8000
        return
    assets = dist / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    index = dist / "index.html"

    @app.get("/", include_in_schema=False)
    def _index() -> FileResponse:
        return FileResponse(index)

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        static_file = _safe_static_file(dist, full_path)
        if static_file is not None:
            return FileResponse(static_file)
        return FileResponse(index)  # client-side routing owns everything else


app = create_app()


# re-exported for any legacy import site
__all__ = ["app", "create_app", "Path"]
