"""Audit log browsing and chain verification."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import ColumnElement, and_, func, select, true

from app.api.deps import ANY_ROLE, AUDITOR_OR_OWNER, CurrentUser
from app.audit.log import append_event, verify_chain
from app.db.models import AuditEvent
from app.db.session import session_scope

router = APIRouter(tags=["audit"])


@router.get("/audit")
def list_audit(
    user: CurrentUser = Depends(ANY_ROLE),
    case_id: str | None = None,
    actor: str | None = Query(None, max_length=200),
    event_type: str | None = Query(None, max_length=60),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    conds: list[ColumnElement[bool]] = []
    if case_id:
        try:
            conds.append(AuditEvent.case_id == uuid.UUID(case_id))
        except ValueError as exc:
            raise HTTPException(422, "case_id must be a UUID") from exc
    if actor:
        conds.append(AuditEvent.actor.ilike(f"%{actor}%"))
    if event_type:
        conds.append(AuditEvent.event_type.ilike(f"{event_type}%"))
    where = and_(*conds) if conds else true()
    with session_scope() as s:
        total = s.execute(select(func.count()).select_from(AuditEvent).where(where)).scalar_one()
        rows = (
            s.execute(
                select(AuditEvent)
                .where(where)
                .order_by(AuditEvent.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        types = [
            t
            for (t,) in s.execute(
                select(AuditEvent.event_type).distinct().order_by(AuditEvent.event_type)
            )
        ]
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "event_types": types,
            "items": [
                {
                    "id": e.id,
                    "ts": e.ts.isoformat(),
                    "case_id": str(e.case_id) if e.case_id else None,
                    "actor": e.actor,
                    "event_type": e.event_type,
                    "payload": e.payload,
                    "hash": e.hash,
                    "prev_hash": e.prev_hash,
                }
                for e in rows
            ],
        }


@router.get("/audit/verify")
def verify(user: CurrentUser = Depends(AUDITOR_OR_OWNER)) -> dict[str, Any]:
    with session_scope() as s:
        result = verify_chain(s)
    with session_scope() as s:
        append_event(
            s,
            "audit.verified",
            user.email,
            None,
            {"ok": result["ok"], "events_checked": result["events_checked"]},
        )
    return result
