"""Usage sink: writes LLM token/latency accounting to ap.llm_calls (no prompt bodies)."""

from __future__ import annotations

import uuid
from typing import Any

from app.db.models import LlmCall
from app.db.session import session_scope


def record_llm_usage(rec: dict[str, Any]) -> None:
    with session_scope() as s:
        s.add(
            LlmCall(
                case_id=uuid.UUID(rec["case_id"]) if rec.get("case_id") else None,
                agent=rec["agent"],
                provider=rec["provider"],
                model=rec["model"],
                prompt_name=rec["prompt_name"],
                prompt_version=rec["prompt_version"],
                tokens_in=rec["tokens_in"],
                tokens_out=rec["tokens_out"],
                latency_ms=rec["latency_ms"],
                cost_estimate=rec["cost_estimate"],
                success=rec["success"],
            )
        )
