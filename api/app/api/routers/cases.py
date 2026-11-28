"""Cases: list, detail, PDF, live events (SSE) and human actions."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, case, func, select, true
from sse_starlette.sse import EventSourceResponse

from app.api.deps import ANY_ROLE, CLERK_OR_OWNER, CurrentUser
from app.api.presenters import action_permissions, case_summary
from app.config import get_settings
from app.db.models import (
    AgentMemory,
    AuditEvent,
    Case,
    ErpVendor,
    ExtractedInvoiceRow,
    HumanActionRow,
    InvoiceFile,
    LlmCall,
    MatchResultRow,
    User,
    WriteupRow,
)
from app.db.session import session_scope
from app.domain.policy import parse_policy
from app.schemas.models import HumanAction, HumanEdits, Policy

router = APIRouter(tags=["cases"])
TERMINAL = ("posted", "rejected", "observed", "failed")
SEVERITY_RANK = case(
    {"critical": 4, "major": 3, "minor": 2, "info": 1}, value=Case.max_severity, else_=0
)


def _policy() -> Policy:
    return parse_policy(Path(get_settings().policy_path).read_text(encoding="utf-8"))[0]


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(404, "Case not found") from exc


@router.get("/cases")
def list_cases(
    user: CurrentUser = Depends(ANY_ROLE),
    status: str | None = None,
    severity: str | None = None,
    vendor_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(None, max_length=60),
    sort: Literal["newest", "priority"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
) -> dict[str, Any]:
    conds: list[ColumnElement[bool]] = []
    if status:
        conds.append(Case.status.in_(status.split(",")))
    if severity:
        conds.append(Case.max_severity.in_(severity.split(",")))
    if vendor_id:
        conds.append(Case.vendor_id == _uuid(vendor_id))
    if date_from:
        conds.append(func.date(Case.created_at) >= date_from)
    if date_to:
        conds.append(func.date(Case.created_at) <= date_to)
    if q:
        conds.append(Case.invoice_number.ilike(f"%{q}%"))
    where = and_(*conds) if conds else true()
    order = (
        [SEVERITY_RANK.desc(), Case.grand_total.desc().nulls_last(), Case.created_at]
        if sort == "priority"
        else [Case.created_at.desc()]
    )
    with session_scope() as s:
        total = s.execute(select(func.count()).select_from(Case).where(where)).scalar_one()
        rows = s.execute(
            select(Case, ErpVendor.legal_name)
            .outerjoin(ErpVendor, ErpVendor.id == Case.vendor_id)
            .where(where)
            .order_by(*order)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        files = (
            {
                f.id: f.filename
                for f in s.execute(
                    select(InvoiceFile).where(
                        InvoiceFile.id.in_([r[0].invoice_file_id for r in rows])
                    )
                ).scalars()
            }
            if rows
            else {}
        )
        items = [
            {**case_summary(c, name), "filename": files.get(c.invoice_file_id)} for c, name in rows
        ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _timeline(events: list[AuditEvent]) -> list[dict[str, Any]]:
    out = []
    for e in events:
        out.append(
            {
                "id": e.id,
                "ts": e.ts.isoformat(),
                "actor": e.actor,
                "event_type": e.event_type,
                "payload": e.payload,
            }
        )
    return out


@router.get("/cases/{case_id}")
def get_case(
    case_id: str, request: Request, user: CurrentUser = Depends(ANY_ROLE)
) -> dict[str, Any]:
    cid = _uuid(case_id)
    with session_scope() as s:
        c = s.get(Case, cid)
        if c is None:
            raise HTTPException(404, "Case not found")
        vendor = s.get(ErpVendor, c.vendor_id) if c.vendor_id else None
        file_row = s.get(InvoiceFile, c.invoice_file_id)
        extracted = s.get(ExtractedInvoiceRow, cid)
        match = s.get(MatchResultRow, cid)
        writeup = s.get(WriteupRow, cid)
        events = list(
            s.execute(
                select(AuditEvent).where(AuditEvent.case_id == cid).order_by(AuditEvent.id)
            ).scalars()
        )
        actions = s.execute(
            select(HumanActionRow, User.email)
            .join(User, User.id == HumanActionRow.user_id)
            .where(HumanActionRow.case_id == cid)
            .order_by(HumanActionRow.id)
        ).all()
        usage = s.execute(
            select(
                func.count(),
                func.coalesce(func.sum(LlmCall.tokens_in), 0),
                func.coalesce(func.sum(LlmCall.tokens_out), 0),
                func.coalesce(func.sum(LlmCall.cost_estimate), 0),
            ).where(LlmCall.case_id == cid)
        ).one()
        memory_ids: set[int] = set()
        if match is not None:
            memory_ids |= {
                int(m) for m in match.data.get("applied_memory_ids", []) if str(m).isdigit()
            }
        for e in events:
            if e.event_type == "agent.step.completed":
                memory_ids |= {
                    int(m)
                    for m in e.payload.get("summary", {}).get("hints_applied", [])
                    if str(m).isdigit()
                }
        memories = (
            list(s.execute(select(AgentMemory).where(AgentMemory.id.in_(memory_ids))).scalars())
            if memory_ids
            else []
        )
        proposed = list(
            s.execute(select(AgentMemory).where(AgentMemory.created_from_case_id == cid)).scalars()
        )
        waiting = (
            c.status == "awaiting_approval"
            and request.app.state.runtime.runner.is_waiting_for_human(case_id)
        )
        policy = _policy()
        return {
            **case_summary(c, vendor.legal_name if vendor else None),
            "vendor": {
                "id": str(vendor.id),
                "code": vendor.code,
                "legal_name": vendor.legal_name,
                "gstin": vendor.gstin,
                "payment_terms_days": vendor.payment_terms_days,
            }
            if vendor
            else None,
            "file": {
                "filename": file_row.filename if file_row else None,
                "url": f"/api/cases/{case_id}/file",
                "sha256": file_row.sha256 if file_row else None,
            },
            "policy_version_hash": c.policy_version_hash,
            "extracted": _redact_bank(extracted.data) if extracted else None,
            "boxes": extracted.boxes if extracted else {},
            "match": match.data if match else None,
            "decision_detail": c.decision_json,
            "execution": c.execution_json,
            "writeup": {
                "summary": writeup.summary,
                "email_draft": writeup.email_draft,
                "explanations": writeup.explanations,
                "generated_by": writeup.generated_by,
                "prompt_versions": writeup.prompt_versions,
            }
            if writeup
            else None,
            "applied_memory": [
                {
                    "id": m.id,
                    "kind": m.kind,
                    "scope": m.scope,
                    "content": m.content,
                    "status": m.status,
                }
                for m in memories
            ],
            "proposed_memory": [
                {"id": m.id, "kind": m.kind, "content": m.content, "status": m.status}
                for m in proposed
            ],
            "human_actions": [
                {
                    "action": a.action,
                    "user": email,
                    "comment": a.comment,
                    "edits": a.edits,
                    "at": a.created_at.isoformat(),
                }
                for a, email in actions
            ],
            "timeline": _timeline(events),
            "llm_usage": {
                "calls": usage[0],
                "tokens_in": int(usage[1]),
                "tokens_out": int(usage[2]),
                "cost_estimate": str(usage[3]),
            },
            "permissions": action_permissions(
                user.role, c, policy, bool(extracted and extracted.data), waiting
            ),
            "candidate_po_lines": _candidate_lines(extracted.data if extracted else None, case_id),
        }


def _candidate_lines(data: dict[str, Any] | None, case_id: str) -> list[dict[str, Any]]:
    """PO lines a reviewer may link invoice lines to in "Edit match" (same rules as the Matcher)."""
    if not data:
        return []
    from app.domain.matching import candidate_pos
    from app.erp.sql_repo import SqlErpRepository
    from app.schemas.models import ExtractedInvoice

    inv = ExtractedInvoice.model_validate(data)
    ctx = SqlErpRepository().context_for(inv, exclude_case_id=case_id)
    pos = candidate_pos(inv, ctx) or ctx.purchase_orders
    return [
        {
            "po_number": po.po_number,
            "line_no": pl.line_no,
            "item_code": pl.item_code,
            "description": pl.description,
            "hsn_code": pl.hsn_code,
            "uom": pl.uom,
            "qty_ordered": str(pl.qty_ordered),
            "unit_price": str(pl.unit_price),
            "gst_rate": str(pl.gst_rate),
        }
        for po in pos
        for pl in po.lines
    ]


def _redact_bank(data: dict[str, Any]) -> dict[str, Any]:
    """Show only the last 4 digits of bank details in the UI."""
    out = dict(data)
    for key in ("bank_account_number", "bank_ifsc"):
        value = out.get(key)
        if value:
            out[key] = "•" * max(len(value) - 4, 0) + value[-4:]
    return out


@router.get("/cases/{case_id}/file")
def get_case_file(case_id: str, user: CurrentUser = Depends(ANY_ROLE)) -> FileResponse:
    with session_scope() as s:
        c = s.get(Case, _uuid(case_id))
        if c is None:
            raise HTTPException(404, "Case not found")
        f = s.get(InvoiceFile, c.invoice_file_id)
        assert f is not None
        path, name = f.storage_path, f.filename
    if not Path(path).exists():
        raise HTTPException(404, "File missing from storage")
    return FileResponse(
        path, media_type="application/pdf", filename=name, content_disposition_type="inline"
    )


@router.get("/cases/{case_id}/events")
async def case_events(
    case_id: str, request: Request, user: CurrentUser = Depends(ANY_ROLE)
) -> EventSourceResponse:
    """Server-sent events: every audit event for the case, then status updates until it settles."""
    cid = _uuid(case_id)

    def fetch(after: int) -> tuple[list[AuditEvent], str | None]:
        with session_scope() as s:
            rows = list(
                s.execute(
                    select(AuditEvent)
                    .where(AuditEvent.case_id == cid, AuditEvent.id > after)
                    .order_by(AuditEvent.id)
                ).scalars()
            )
            c = s.get(Case, cid)
            return rows, c.status if c else None

    async def stream() -> Any:
        last_id, last_status, idle = 0, None, 0
        while True:
            if await request.is_disconnected():
                break
            rows, status = await asyncio.to_thread(fetch, last_id)
            for e in rows:
                last_id = e.id
                yield {
                    "event": "step",
                    "id": str(e.id),
                    "data": json.dumps(
                        {
                            "ts": e.ts.isoformat(),
                            "actor": e.actor,
                            "event_type": e.event_type,
                            "payload": e.payload,
                        }
                    ),
                }
            if status != last_status:
                last_status = status
                yield {"event": "status", "data": json.dumps({"status": status})}
            settled = status in TERMINAL or status == "awaiting_approval"
            idle = idle + 1 if (settled and not rows) else 0
            if idle >= 4:
                break
            await asyncio.sleep(0.5)

    return EventSourceResponse(stream(), ping=15)


class ActionIn(BaseModel):
    action: Literal["approve", "reject", "edit"]
    comment: str = Field(default="", max_length=2000)
    edits: HumanEdits | None = None


@router.post("/cases/{case_id}/actions", status_code=202)
def act_on_case(
    case_id: str, body: ActionIn, request: Request, user: CurrentUser = Depends(CLERK_OR_OWNER)
) -> dict[str, Any]:
    runtime = request.app.state.runtime
    with session_scope() as s:
        c = s.get(Case, _uuid(case_id))
        if c is None:
            raise HTTPException(404, "Case not found")
        has_extraction = bool((row := s.get(ExtractedInvoiceRow, c.id)) and row.data)
        waiting = c.status == "awaiting_approval" and runtime.runner.is_waiting_for_human(case_id)
        perms = action_permissions(user.role, c, _policy(), has_extraction, waiting)
    perm = perms[body.action]
    if not perm["allowed"]:
        code = 409 if perm["reason"] == "Case is not awaiting approval" else 403
        raise HTTPException(code, perm["reason"])
    if body.action == "edit" and (
        body.edits is None or not (body.edits.line_overrides or body.edits.field_overrides)
    ):
        raise HTTPException(422, "An edit needs line_overrides or field_overrides")
    if body.action == "reject" and len(body.comment.strip()) < 3:
        raise HTTPException(422, "Please give a reason when rejecting")
    action = HumanAction(
        action=body.action,
        user_email=user.email,
        user_role=user.role,
        comment=body.comment,
        edits=body.edits,
    )
    runtime.submit(runtime.runner.resume, case_id, action)
    return {"case_id": case_id, "accepted": body.action}
