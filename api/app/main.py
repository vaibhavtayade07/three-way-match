"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from app.api.errors import RequestIdMiddleware, configure_logging, install_error_handlers
from app.api.limits import limiter
from app.api.runtime import Runtime
from app.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from app.agents.runtime import make_runner

    settings = get_settings()
    runner, pool = make_runner(settings)
    runtime = Runtime(
        runner=runner,
        pool=pool,
        settings=settings,
        workers=ThreadPoolExecutor(max_workers=4, thread_name_prefix="case"),
    )
    app.state.runtime = runtime
    runtime.recover()
    yield
    runtime.close()


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    app = FastAPI(
        title="Three-Way Match Agent API",
        version="0.1.0",
        description="Governed AI agents for AP three-way matching (PO ↔ GRN ↔ invoice).",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.limiter = limiter
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="twm_session",
        max_age=8 * 3600,
        same_site="lax",
        https_only=settings.cookie_secure,
    )
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)

    from app.api.routers import (
        agent,
        audit,
        auth,
        cases,
        evals,
        health,
        invoices,
        memory,
        metrics,
        policy,
    )

    for module in (auth, agent, invoices, cases, memory, audit, policy, metrics, evals, health):
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
