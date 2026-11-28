"""Matcher agent (A): deterministic matching; LLM only picks among ambiguous candidates."""

from __future__ import annotations

from typing import Any

from app.agents.deps import AgentDeps
from app.agents.state import CaseState, dump, get_model
from app.domain.matching import match_invoice
from app.domain.money import to_decimal
from app.schemas.models import ExtractedInvoice, HumanAction, MemoryRef

EDITABLE_FIELDS = ("po_reference", "invoice_number", "place_of_supply_state_code")


def apply_field_overrides(inv: ExtractedInvoice, overrides: dict[str, str]) -> ExtractedInvoice:
    """Human extraction corrections. Only safe header fields; money is never editable here."""
    update: dict[str, Any] = {k: v for k, v in overrides.items() if k in EDITABLE_FIELDS}
    meta = dict(inv.field_meta)
    from app.schemas.models import FieldMeta

    for k in update:
        meta[k] = FieldMeta(source="human", confidence=to_decimal("1"))
    return inv.model_copy(update={**update, "field_meta": meta})


def make_matcher(deps: AgentDeps) -> Any:
    def matcher(state: CaseState) -> tuple[dict[str, Any], dict[str, Any]]:
        case_id = state["case_id"]
        deps.store.set_status(case_id, "matching")
        policy, _ = deps.policy()
        inv = get_model(state, "extracted", ExtractedInvoice)
        assert inv is not None, "matcher requires an extracted invoice"
        action = get_model(state, "human_action", HumanAction)
        overrides = []
        if action is not None and action.action == "edit" and action.edits is not None:
            inv = apply_field_overrides(inv, action.edits.field_overrides)
            overrides = action.edits.line_overrides
        ctx = deps.repo.context_for(inv, exclude_case_id=case_id)
        memory = deps.memory.active_for(ctx.vendor.id if ctx.vendor else None)
        match = match_invoice(
            inv,
            ctx,
            policy,
            memory=memory,
            disambiguate=deps.gateway.disambiguator(case_id),
            overrides=overrides,
        )
        used = set(match.applied_memory_ids)
        applied = [m for m in state.get("applied_memory", []) if m.get("kind") == "extraction_hint"]
        applied += [m.model_dump(mode="json") for m in memory if m.id in used]
        deps.store.save_match(case_id, match)
        summary = {
            "lines": len(match.line_matches),
            "matched": sum(1 for lm in match.line_matches if lm.po_line_no is not None),
            "methods": sorted({lm.method for lm in match.line_matches}),
            "exceptions": [f"{e.code.value}:{e.severity}" for e in match.exceptions],
            "memory_applied": sorted(used),
        }
        return (
            {
                "match": dump(match),
                "extracted": dump(inv),
                "erp_context": dump(ctx),
                "applied_memory": applied,
            },
            summary,
        )

    return matcher


def memory_refs(state: CaseState) -> list[MemoryRef]:
    return [MemoryRef.model_validate(m) for m in state.get("applied_memory", [])]
