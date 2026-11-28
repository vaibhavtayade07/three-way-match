"""Executor agent (X). The ONLY module that writes ``erp.ap_ledger_entries`` / ``erp.payment_status``.

Defence in depth (invariant §4.4): immediately before posting it reloads the current policy,
re-runs the decision and re-checks the approver's authority. It trusts nothing upstream.
Posting is idempotent on vendor_id + invoice_number + invoice_date (invariant §4.5).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.agents.deps import AGENT_ID, AgentDeps
from app.agents.matcher import memory_refs
from app.agents.state import CaseState, dump, get_model
from app.domain.policy import decide, required_approver
from app.erp.repository import LedgerPosting, idempotency_key
from app.schemas.models import (
    DecisionOutcome,
    ExecutionResult,
    ExtractedInvoice,
    HumanAction,
    MatchResult,
)

AUTO_OUTCOMES = (DecisionOutcome.AUTO_APPROVE, DecisionOutcome.APPROVE_WITH_NOTE)


def precheck(state: CaseState, deps: AgentDeps) -> str | None:
    """Return a reason to block posting, or None if posting is allowed right now."""
    inv = get_model(state, "extracted", ExtractedInvoice)
    match = get_model(state, "match", MatchResult)
    if inv is None or match is None or match.vendor_id is None:
        return "no verified invoice/vendor to post"
    level = state["autonomy_level"]
    if level == "L0":
        return "autonomy L0 never posts"
    policy, policy_hash = deps.policy()
    fresh = decide(match, policy, level, policy_hash, memory_refs(state))
    critical = [
        e.code.value
        for e in match.exceptions
        if e.code.value in policy.critical_exceptions or e.severity == "critical"
    ]
    action = get_model(state, "human_action", HumanAction)
    if action is None or action.action != "approve":
        if not fresh.auto_execute or fresh.outcome not in AUTO_OUTCOMES:
            return f"re-check failed: policy now says {fresh.outcome.value} without auto-execution"
        if critical:
            return "re-check failed: critical exception present " + ", ".join(critical)
        return None
    if action.user_role == "auditor":
        return "auditors cannot approve"
    needed = required_approver(match, policy)
    if needed == "ap_owner" and action.user_role != "ap_owner":
        return "re-check failed: only the AP owner may approve this case"
    return None


def make_executor(deps: AgentDeps) -> Any:
    def executor(state: CaseState) -> tuple[dict[str, Any], dict[str, Any]]:
        case_id = state["case_id"]
        blocked = precheck(state, deps)
        if blocked is not None:
            result = ExecutionResult(posted=False, blocked_reason=blocked)
            deps.store.save_execution(case_id, result, None)
            deps.audit.record(
                "execution.blocked", f"{AGENT_ID}/executor", case_id, {"reason": blocked}
            )
            return {"execution": dump(result)}, {"posted": False, "blocked_reason": blocked}

        inv = get_model(state, "extracted", ExtractedInvoice)
        match = get_model(state, "match", MatchResult)
        assert inv is not None and match is not None and match.vendor_id is not None
        vendor = deps.repo.get_vendor(match.vendor_id)
        terms = vendor.payment_terms_days if vendor else 30
        action = get_model(state, "human_action", HumanAction)
        posted_by = action.user_email if action else AGENT_ID
        key = idempotency_key(match.vendor_id, inv.invoice_number, inv.invoice_date)
        due = inv.invoice_date + timedelta(days=terms)
        outcome = deps.repo.post_invoice(
            LedgerPosting(
                idempotency_key=key,
                case_id=case_id,
                vendor_id=match.vendor_id,
                invoice_number=inv.invoice_number,
                invoice_date=inv.invoice_date,
                amount=inv.grand_total,
                posted_by=posted_by,
                allocations=tuple(a for lm in match.line_matches for a in lm.allocations),
                due_date=due,
            )
        )
        if outcome.created:
            deps.repo.set_payment_status(key, "released", due)
        notifications = []
        if action is None:
            notifications.append(
                f"owner notified: case {case_id} auto-posted at {state['autonomy_level']}"
            )
        result = ExecutionResult(
            posted=outcome.created,
            already_posted=not outcome.created,
            idempotency_key=key,
            ledger_entry_id=outcome.ledger_entry_id,
            payment_status="released",
            due_date=due,
            notifications=notifications,
        )
        deps.store.save_execution(case_id, result, match)
        deps.audit.record(
            "ledger.posted" if outcome.created else "ledger.duplicate_prevented",
            posted_by if action else f"{AGENT_ID}/executor",
            case_id,
            {
                "idempotency_key": key,
                "ledger_entry_id": outcome.ledger_entry_id,
                "amount": str(inv.grand_total),
                "due_date": due.isoformat(),
            },
        )
        for note in notifications:
            deps.audit.record(
                "notification.sent",
                f"{AGENT_ID}/executor",
                case_id,
                {"to": "ap_owner", "message": note},
            )
        return (
            {"execution": dump(result)},
            {"posted": outcome.created, "already_posted": not outcome.created},
        )

    return executor
