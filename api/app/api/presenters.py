"""Serialisation helpers and the action-permission rules shown in the UI."""

from __future__ import annotations

from typing import Any

from app.db.models import Case
from app.domain.money import format_inr
from app.schemas.models import Policy


def permission(allowed: bool, reason: str | None = None) -> dict[str, Any]:
    return {"allowed": allowed, "reason": None if allowed else reason}


def action_permissions(
    role: str, case: Case, policy: Policy, has_extraction: bool, waiting: bool
) -> dict[str, dict[str, Any]]:
    """Who may approve / reject / edit this case right now, and why not (SPEC §9.4, §14.2)."""
    if case.status != "awaiting_approval" or not waiting:
        no = permission(False, "Case is not awaiting approval")
        return {"approve": no, "reject": no, "edit": no}
    if role == "auditor":
        no = permission(False, "Auditors have read-only access")
        return {"approve": no, "reject": no, "edit": no}
    decision = case.decision_json or {}
    needed = decision.get("required_approver_role") or "ap_owner"
    critical = [c for c in decision.get("blocking_codes", []) if c in policy.critical_exceptions]
    approve = reject = permission(True)
    if role == "ap_clerk" and needed == "ap_owner":
        if critical or not decision:
            why = (
                "Clerks cannot approve critical exceptions ("
                + (", ".join(critical) or "unreadable document")
                + ")"
            )
        else:
            why = (
                f"Amount above the clerk approval limit of ₹"
                f"{format_inr(policy.clerk_approval_limit)}"
            )
        approve = permission(False, why)
        reject = permission(False, why.replace("approve", "decide"))
    if not has_extraction:
        approve = permission(False, "Nothing can be posted: the document could not be read")
    edit = permission(has_extraction, "Nothing to re-match: the document could not be read")
    return {"approve": approve, "reject": reject, "edit": edit}


def case_summary(case: Case, vendor_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(case.id),
        "status": case.status,
        "decision": case.decision,
        "auto_execute": (case.decision_json or {}).get("auto_execute"),
        "required_approver_role": (case.decision_json or {}).get("required_approver_role"),
        "blocking_codes": (case.decision_json or {}).get("blocking_codes", []),
        "max_severity": case.max_severity,
        "waiting_reason": case.waiting_reason,
        "grand_total": str(case.grand_total) if case.grand_total is not None else None,
        "invoice_number": case.invoice_number,
        "invoice_date": case.invoice_date.isoformat() if case.invoice_date else None,
        "vendor_id": str(case.vendor_id) if case.vendor_id else None,
        "vendor_name": vendor_name,
        "autonomy_level": case.autonomy_level_at_run,
        "duplicate_file": case.duplicate_file,
        "error": case.error,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "decided_at": case.decided_at.isoformat() if case.decided_at else None,
        "closed_at": case.closed_at.isoformat() if case.closed_at else None,
    }
