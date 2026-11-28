"""Writer agent (O): summary, per-exception explanations, vendor email draft (never sent)."""

from __future__ import annotations

from typing import Any

from app.agents.deps import AgentDeps
from app.agents.state import CaseState, dump, get_model
from app.schemas.models import Decision, ErpContext, ExtractedInvoice, MatchResult


def make_writer(deps: AgentDeps) -> Any:
    def writer(state: CaseState) -> tuple[dict[str, Any], dict[str, Any]]:
        case_id = state["case_id"]
        match = get_model(state, "match", MatchResult)
        decision = get_model(state, "decision", Decision)
        inv = get_model(state, "extracted", ExtractedInvoice)
        ctx = get_model(state, "erp_context", ErpContext)
        vendor_name = ctx.vendor.legal_name if ctx and ctx.vendor else None
        writeup = deps.gateway.write_case(match, decision, inv, vendor_name, case_id)
        deps.store.save_writeup(case_id, writeup)
        return (
            {"writeup": dump(writeup)},
            {
                "generated_by": writeup.generated_by,
                "email_draft": writeup.email_draft is not None,
                "prompt_versions": writeup.prompt_versions,
            },
        )

    return writer
