"""App factory: `uvicorn studypilot.api.app:create_app --factory`."""

import asyncio
from functools import lru_cache
from pathlib import Path

import structlog
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import Connection

import studypilot.models  # noqa: F401  # pyright: ignore[reportUnusedImport]  # full metadata
from studypilot.ai.telemetry import configure_tracing
from studypilot.api.errors import PROBLEM_RESPONSES, install_error_handlers
from studypilot.api.links import router as links_router
from studypilot.api.middleware import RequestContextMiddleware
from studypilot.api.sse import router as sse_router
from studypilot.api.usage import router as usage_router
from studypilot.auth.csrf import check_origin
from studypilot.auth.router import router as auth_router
from studypilot.calendar.router import router as calendar_router
from studypilot.capture.router import router as capture_router
from studypilot.core.config import get_settings
from studypilot.core.db import get_engine
from studypilot.core.logging import configure_logging
from studypilot.courses.router import router as courses_router
from studypilot.learning.router import router as learning_router
from studypilot.materials.router import router as materials_router
from studypilot.practice.router import router as practice_router

log = structlog.get_logger("studypilot.api")
ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"

router = APIRouter(
    prefix="/api",
    dependencies=[Depends(check_origin)],  # every unsafe request
    responses=PROBLEM_RESPONSES,
)


@router.get("/health")
async def health() -> dict[str, str]:
    """200 when the process is up."""
    return {"status": "ok"}


@lru_cache
def _migration_heads() -> frozenset[str]:
    return frozenset(ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_heads())


def _migrations_current(conn: Connection) -> bool:
    return frozenset(MigrationContext.configure(conn).get_current_heads()) == _migration_heads()


@router.get("/ready")
async def ready() -> JSONResponse:
    """200 when the database is reachable and migrations are current."""
    try:
        async with asyncio.timeout(3), get_engine().connect() as conn:
            current = await conn.run_sync(_migrations_current)
    except Exception as e:
        log.warning("not_ready", error=type(e).__name__)
        return JSONResponse({"status": "database_unavailable"}, status_code=503)
    if not current:
        return JSONResponse({"status": "migrations_pending"}, status_code=503)
    return JSONResponse({"status": "ready"})


router.include_router(auth_router)
router.include_router(calendar_router)
router.include_router(courses_router)
router.include_router(capture_router)
router.include_router(materials_router)
router.include_router(learning_router)
router.include_router(practice_router)
router.include_router(usage_router)
router.include_router(links_router)
router.include_router(sse_router)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.env != "dev")
    configure_tracing("studypilot-api")
    app = FastAPI(
        title="StudyPilot",
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
        generate_unique_id_function=lambda route: route.name,
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(router)
    return app
