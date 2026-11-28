"""Graph state (SPEC §9.3).

Values are stored as JSON-ready dicts (``model_dump(mode="json")``) rather than Pydantic
objects so the Postgres checkpoint never depends on pickling app classes and Decimals
survive as strings. Each node parses what it needs with ``get_model``.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class CaseState(TypedDict, total=False):
    case_id: str
    invoice_file_id: str
    autonomy_level: Literal["L0", "L1", "L2", "L3"]
    policy_version_hash: str
    extracted: dict[str, Any] | None       # ExtractedInvoice
    erp_context: dict[str, Any] | None     # ErpContext
    match: dict[str, Any] | None           # MatchResult
    applied_memory: list[dict[str, Any]]   # MemoryRef
    decision: dict[str, Any] | None        # Decision
    writeup: dict[str, Any] | None         # Writeup
    human_action: dict[str, Any] | None    # HumanAction
    execution: dict[str, Any] | None       # ExecutionResult
    errors: list[str]


def get_model(state: CaseState, key: str, model: type[M]) -> M | None:
    raw = state.get(key)  # type: ignore[misc]
    if raw is None:
        return None
    return model.model_validate(raw)


def dump(obj: BaseModel | None) -> dict[str, Any] | None:
    return obj.model_dump(mode="json") if obj is not None else None
