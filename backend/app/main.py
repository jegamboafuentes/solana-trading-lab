"""Solana Trading Lab API."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.routes import router
from app.config import get_settings
from app.database import session_scope
from app.exchange.errors import ExchangeError, ExchangeNotFound, ExchangeRateLimited
from app.security.logging import configure_logging
from app.services.errors import AppError
from app.services.seed import seed

logger = logging.getLogger(__name__)


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api") or request.url.path in {"/health", "/ready"}:
            response.headers["Cache-Control"] = "no-store"
        return response


def _alembic_ini() -> Path:
    candidates = [Path.cwd() / "alembic.ini", Path(__file__).resolve().parents[1] / "alembic.ini"]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError("alembic.ini not found")


def run_migrations() -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.engine.url import make_url

    settings = get_settings()
    database = make_url(settings.database_url).database
    if settings.database_url.startswith("sqlite") and database:
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    ini = _alembic_ini()
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "alembic"))
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    run_migrations()
    with session_scope() as db:
        seed(db, settings)
    runner = None
    if settings.scheduler_enabled:
        from app.services.scheduler import start_scheduler

        runner = start_scheduler()
        logger.info("Paper worker started. Live order submission stays off.")
    if settings.uses_mock_exchange:
        logger.info("Using the mock exchange. Coinbase is not called.")
    else:
        logger.info("Coinbase adapter is configured. Order submission stays off.")
    yield
    if runner is not None:
        runner.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Solana Trading Lab", version="0.1.0", lifespan=lifespan)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(router)

    @app.exception_handler(AppError)
    async def _app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(ExchangeRateLimited)
    async def _rate_limited(_request: Request, _exc: ExchangeRateLimited) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"error": {"code": "rate_limited", "message": "Coinbase rate limit exceeded. Try again later."}},
        )

    @app.exception_handler(ExchangeNotFound)
    async def _missing(_request: Request, _exc: ExchangeNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "not_found", "message": "The venue does not have that resource."}},
        )

    @app.exception_handler(ExchangeError)
    async def _exchange_error(_request: Request, _exc: ExchangeError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "exchange_error", "message": "The venue read failed."}},
        )

    return app


app = create_app()
