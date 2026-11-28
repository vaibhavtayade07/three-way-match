"""Governed memory (SPEC §11): proposed on human correction, active only after owner approval,
scoped, owned, expiring, and never able to override hard rules."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, or_, select, update

from app.audit.log import append_event
from app.db.models import AgentMemory
from app.db.session import session_scope
from app.schemas.models import MemoryRef, Policy

DEFAULT_TTL = timedelta(days=180)
KINDS = ("extraction_hint", "description_alias", "tolerance_hint")


class MemoryRejected(ValueError):
    pass


def to_ref(row: AgentMemory) -> MemoryRef:
    return MemoryRef(
        id=str(row.id),
        kind=row.kind,
        scope=row.scope,
        vendor_id=str(row.vendor_id) if row.vendor_id else None,
        content=row.content,
    )


def validate_tolerance(content: dict[str, Any], policy: Policy) -> None:
    """tolerance_hint may only tighten: values must be ≥ 0 and ≤ the policy maxima."""
    for key, cap in (
        ("price_tolerance_pct", policy.price_tolerance_pct),
        ("price_tolerance_abs", policy.price_tolerance_abs),
    ):
        if key in content:
            try:
                value = Decimal(str(content[key]))
            except InvalidOperation as exc:
                raise MemoryRejected(f"{key} is not a number") from exc
            if value < 0 or value > cap:
                raise MemoryRejected(f"{key}={value} would loosen policy maximum {cap}")


class MemoryService:
    def expire_due(self) -> int:
        """Mark expired items. Called at read time, so no scheduler is required."""
        with session_scope() as s:
            result = s.execute(
                update(AgentMemory)
                .where(
                    AgentMemory.status.in_(("active", "proposed")),
                    AgentMemory.expires_at <= datetime.now(UTC),
                )
                .values(status="expired")
                .returning(AgentMemory.id)
            ).all()
            for (mid,) in result:
                append_event(s, "memory.expired", "system", None, {"memory_id": mid})
            return len(result)

    def active_for(self, vendor_id: str | None) -> list[MemoryRef]:
        self.expire_due()
        with session_scope() as s:
            cond = AgentMemory.scope == "global"
            if vendor_id:
                cond = or_(
                    cond,
                    and_(
                        AgentMemory.scope == "vendor", AgentMemory.vendor_id == uuid.UUID(vendor_id)
                    ),
                )
            rows = (
                s.execute(
                    select(AgentMemory)
                    .where(
                        AgentMemory.status == "active",
                        AgentMemory.expires_at > datetime.now(UTC),
                        cond,
                    )
                    .order_by(AgentMemory.id)
                )
                .scalars()
                .all()
            )
            return [to_ref(r) for r in rows]

    def propose(
        self,
        *,
        kind: str,
        scope: str,
        vendor_id: str | None,
        content: dict[str, Any],
        case_id: str | None,
        created_by: str,
        owner: str,
        policy: Policy | None = None,
    ) -> int | None:
        """Create a proposed memory unless an identical proposed/active one exists."""
        if kind not in KINDS:
            raise MemoryRejected(f"unknown memory kind {kind}")
        if kind == "tolerance_hint" and policy is not None:
            validate_tolerance(content, policy)
        with session_scope() as s:
            existing = (
                s.execute(
                    select(AgentMemory).where(
                        AgentMemory.kind == kind,
                        AgentMemory.scope == scope,
                        AgentMemory.vendor_id == (uuid.UUID(vendor_id) if vendor_id else None),
                        AgentMemory.status.in_(("proposed", "active")),
                        AgentMemory.content == content,
                    )
                )
                .scalars()
                .first()
            )
            if existing is not None:
                return None
            row = AgentMemory(
                kind=kind,
                scope=scope,
                vendor_id=uuid.UUID(vendor_id) if vendor_id else None,
                content=content,
                created_from_case_id=uuid.UUID(case_id) if case_id else None,
                created_by=created_by,
                owner=owner,
                status="proposed",
                expires_at=datetime.now(UTC) + DEFAULT_TTL,
            )
            s.add(row)
            s.flush()
            append_event(
                s,
                "memory.proposed",
                created_by,
                case_id,
                {"memory_id": row.id, "kind": kind, "scope": scope, "content": content},
            )
            return row.id

    def decide(self, memory_id: int, accept: bool, actor: str, policy: Policy) -> AgentMemory:
        with session_scope() as s:
            row = s.get(AgentMemory, memory_id)
            if row is None:
                raise KeyError(memory_id)
            if accept:
                if row.status != "proposed":
                    raise MemoryRejected(f"memory #{memory_id} is {row.status}, not proposed")
                if row.kind == "tolerance_hint":
                    validate_tolerance(row.content, policy)
                row.status = "active"
            else:
                if row.status not in ("proposed", "active"):
                    raise MemoryRejected(f"memory #{memory_id} is already {row.status}")
                row.status = "revoked"
            row.decided_by, row.decided_at = actor, datetime.now(UTC)
            append_event(
                s,
                "memory.accepted" if accept else "memory.revoked",
                actor,
                row.created_from_case_id,
                {"memory_id": memory_id, "kind": row.kind},
            )
            s.flush()
            return row

    def list(self, status: str | None = None) -> list[AgentMemory]:
        self.expire_due()
        with session_scope() as s:
            q = select(AgentMemory).order_by(AgentMemory.id.desc())
            if status:
                q = q.where(AgentMemory.status == status)
            return list(s.execute(q).scalars().all())
