"""Dashboard KPIs."""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import ANY_ROLE, CurrentUser
from app.db.models import Case, ExceptionRow, HumanActionRow
from app.db.session import session_scope

router = APIRouter(tags=["metrics"])


@router.get("/metrics/summary")
def summary(user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, Any]:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as s:
        total = s.execute(select(func.count()).select_from(Case)).scalar_one()
        today_count = s.execute(
            select(func.count()).select_from(Case).where(Case.created_at >= today)
        ).scalar_one()
        by_status = dict(s.execute(select(Case.status, func.count()).group_by(Case.status)).all())
        posted_ids = [r for (r,) in s.execute(select(Case.id).where(Case.status == "posted"))]
        human_posted = (
            s.execute(
                select(func.count(func.distinct(HumanActionRow.case_id))).where(
                    HumanActionRow.case_id.in_(posted_ids), HumanActionRow.action == "approve"
                )
            ).scalar_one()
            if posted_ids
            else 0
        )
        on_hold = s.execute(
            select(func.coalesce(func.sum(Case.grand_total), 0)).where(
                Case.status == "awaiting_approval"
            )
        ).scalar_one()
        exc = s.execute(
            select(ExceptionRow.code, ExceptionRow.severity, func.count()).group_by(
                ExceptionRow.code, ExceptionRow.severity
            )
        ).all()
        durations = [
            (d - c).total_seconds()
            for c, d in s.execute(
                select(Case.created_at, Case.decided_at).where(
                    Case.decided_at.is_not(None), Case.created_at >= today - timedelta(days=30)
                )
            )
            if d is not None
        ]
        closed = [
            (d - c).total_seconds()
            for c, d in s.execute(
                select(Case.created_at, Case.closed_at).where(
                    Case.closed_at.is_not(None), Case.created_at >= today - timedelta(days=30)
                )
            )
            if d is not None
        ]
    posted = len(posted_ids)
    by_code: dict[str, dict[str, int]] = {}
    for code, severity, count in exc:
        by_code.setdefault(code, {})[severity] = count
    return {
        "cases_total": total,
        "cases_today": today_count,
        "by_status": by_status,
        "posted": posted,
        "auto_posted": posted - human_posted,
        "auto_posted_pct": round(100 * (posted - human_posted) / posted, 1) if posted else None,
        "value_on_hold": str(on_hold if on_hold is not None else Decimal("0")),
        "awaiting_approval": by_status.get("awaiting_approval", 0),
        "exceptions_by_type": [
            {"code": k, "total": sum(v.values()), **v}
            for k, v in sorted(by_code.items(), key=lambda kv: -sum(kv[1].values()))
        ],
        "median_seconds_to_decision": statistics.median(durations) if durations else None,
        "median_seconds_to_close": statistics.median(closed) if closed else None,
    }
