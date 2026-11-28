"""Append-only, hash-chained audit log (SPEC §12).

``hash = sha256(prev_hash || canonical_json(event_without_hash))``. Appends take a
transaction-scoped advisory lock so the chain stays linear under concurrency.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import AuditEvent
from app.db.session import session_scope

GENESIS = "0" * 64
_LOCK_KEY = 7_340_001


def _jsonable(value: Any) -> Any:
    """Make a payload JSON-safe without floats (Decimal/float → str, UUID/date → str)."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, int | str):
        return value
    if isinstance(value, Decimal | float):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump(mode="json"))
    return str(value)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(
    prev_hash: str,
    ts: datetime,
    case_id: str | None,
    actor: str,
    event_type: str,
    payload: dict[str, Any],
) -> str:
    body = {
        "ts": ts.astimezone(UTC).isoformat(),
        "case_id": case_id,
        "actor": actor,
        "event_type": event_type,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return hashlib.sha256((prev_hash + canonical_json(body)).encode("utf-8")).hexdigest()


def append_event(
    session: Session,
    event_type: str,
    actor: str,
    case_id: str | uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append one event inside the caller's transaction."""
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = session.execute(
        select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)
    ).scalar_one_or_none()
    prev = last or GENESIS
    ts = datetime.now(UTC)
    clean = _jsonable(payload or {})
    cid = str(case_id) if case_id else None
    event = AuditEvent(
        ts=ts,
        case_id=uuid.UUID(cid) if cid else None,
        actor=actor,
        event_type=event_type,
        payload=clean,
        prev_hash=prev,
        hash=compute_hash(prev, ts, cid, actor, event_type, clean),
    )
    session.add(event)
    session.flush()
    return event


class AuditLog:
    """Convenience wrapper that appends in its own short transaction."""

    def record(
        self,
        event_type: str,
        actor: str,
        case_id: str | uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        with session_scope() as session:
            append_event(session, event_type, actor, case_id, payload)


def verify_chain(session: Session) -> dict[str, Any]:
    """Recompute the whole chain. Returns ok flag, count and the first broken event (if any)."""
    prev = GENESIS
    count = 0
    rows = session.execute(select(AuditEvent).order_by(AuditEvent.id)).scalars()
    for ev in rows:
        count += 1
        expected = compute_hash(
            prev,
            ev.ts,
            str(ev.case_id) if ev.case_id else None,
            ev.actor,
            ev.event_type,
            ev.payload,
        )
        if ev.prev_hash != prev or ev.hash != expected:
            return {
                "ok": False,
                "events_checked": count,
                "first_break": {
                    "id": ev.id,
                    "event_type": ev.event_type,
                    "ts": ev.ts.isoformat(),
                    "reason": "prev_hash mismatch" if ev.prev_hash != prev else "hash mismatch",
                },
            }
        prev = ev.hash
    return {"ok": True, "events_checked": count, "first_break": None, "head": prev}
