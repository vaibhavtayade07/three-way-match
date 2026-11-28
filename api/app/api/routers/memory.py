"""Governed memory: list, accept, revoke (owner only for changes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import ANY_ROLE, OWNER, CurrentUser
from app.config import get_settings
from app.db.models import AgentMemory
from app.domain.policy import parse_policy
from app.memory.service import MemoryRejected, MemoryService

router = APIRouter(tags=["memory"])


def _out(m: AgentMemory) -> dict[str, Any]:
    return {
        "id": m.id,
        "scope": m.scope,
        "vendor_id": str(m.vendor_id) if m.vendor_id else None,
        "kind": m.kind,
        "content": m.content,
        "created_from_case_id": str(m.created_from_case_id) if m.created_from_case_id else None,
        "created_by": m.created_by,
        "owner": m.owner,
        "status": m.status,
        "created_at": m.created_at.isoformat(),
        "expires_at": m.expires_at.isoformat(),
        "decided_by": m.decided_by,
        "decided_at": m.decided_at.isoformat() if m.decided_at else None,
    }


@router.get("/memory")
def list_memory(status: str | None = None, user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, Any]:
    return {"items": [_out(m) for m in MemoryService().list(status)]}


def _decide(memory_id: int, accept: bool, user: CurrentUser) -> dict[str, Any]:
    policy, _ = parse_policy(Path(get_settings().policy_path).read_text(encoding="utf-8"))
    try:
        row = MemoryService().decide(memory_id, accept, user.email, policy)
    except KeyError as exc:
        raise HTTPException(404, "Memory not found") from exc
    except MemoryRejected as exc:
        raise HTTPException(409, str(exc)) from exc
    return _out(row)


@router.post("/memory/{memory_id}/accept")
def accept_memory(memory_id: int, user: CurrentUser = Depends(OWNER)) -> dict[str, Any]:
    return _decide(memory_id, True, user)


@router.post("/memory/{memory_id}/revoke")
def revoke_memory(memory_id: int, user: CurrentUser = Depends(OWNER)) -> dict[str, Any]:
    return _decide(memory_id, False, user)
