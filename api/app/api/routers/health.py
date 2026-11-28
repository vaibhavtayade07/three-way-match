"""Public health check: database + LLM provider configuration (no external calls)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import get_settings
from app.db.session import session_scope

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> JSONResponse:
    settings = get_settings()
    db_ok, db_error = True, None
    try:
        with session_scope() as s:
            s.execute(text("SELECT 1"))
    except Exception as exc:
        db_ok, db_error = False, type(exc).__name__
    provider = settings.llm_provider
    key_needed = {
        "anthropic": settings.anthropic_api_key,
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
    }
    llm_ok = provider in ("mock", "ollama") or bool(key_needed.get(provider))
    body: dict[str, Any] = {
        "status": "ok" if db_ok and llm_ok else "degraded",
        "database": {"ok": db_ok, "error": db_error},
        "llm": {"provider": provider, "configured": llm_ok, "mock": provider == "mock"},
    }
    return JSONResponse(body, status_code=200 if db_ok else 503)
