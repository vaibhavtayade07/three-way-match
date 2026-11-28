"""Intake agent (D): PDF text, QR, masked extraction, deterministic re-validation, ERP fetch."""

from __future__ import annotations

import re
from typing import Any

from app.agents.deps import AgentDeps
from app.agents.state import CaseState, dump
from app.ingest.pdf_text import WordBox, find_boxes
from app.ingest.pipeline import run_intake
from app.schemas.models import ExceptionCode, ExceptionItem, ExtractedInvoice, MatchResult

GSTIN_IN_TEXT = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
BOX_FIELDS = (
    "invoice_number",
    "supplier_gstin",
    "po_reference",
    "grand_total",
    "subtotal_taxable",
    "invoice_date",
)


def _extraction_hints(deps: AgentDeps, raw_text: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Active extraction_hint memories for any supplier GSTIN visible in the text."""
    vendor_ids: list[str | None] = [None]
    get_by_gstin = getattr(deps.repo, "get_vendor_by_gstin", None)
    if get_by_gstin is not None:
        for gstin in dict.fromkeys(GSTIN_IN_TEXT.findall(raw_text)):
            vendor = get_by_gstin(gstin)
            if vendor is not None:
                vendor_ids.append(vendor.id)
    hints: list[str] = []
    applied: list[dict[str, Any]] = []
    seen: set[str] = set()
    for vid in vendor_ids:
        for mem in deps.memory.active_for(vid):
            if mem.kind == "extraction_hint" and mem.id not in seen:
                seen.add(mem.id)
                hints.append(str(mem.content.get("hint", mem.content)))
                applied.append(mem.model_dump(mode="json"))
    return hints, applied


def _boxes(words: list[WordBox], inv: ExtractedInvoice, page: tuple[Any, Any]) -> dict[str, Any]:
    from app.domain.money import format_inr

    found: dict[str, Any] = {"page_width": page[0], "page_height": page[1], "fields": {}}
    for name in BOX_FIELDS:
        value = getattr(inv, name, None)
        if value is None:
            continue
        text = format_inr(value) if name in ("grand_total", "subtotal_taxable") else str(value)
        hits = find_boxes(words, text)
        if hits:
            found["fields"][name] = [
                {k: w[k] for k in ("page", "x0", "top", "x1", "bottom")} for w in hits
            ]
    return found


def make_intake(deps: AgentDeps) -> Any:
    def intake(state: CaseState) -> tuple[dict[str, Any], dict[str, Any]]:
        case_id = state["case_id"]
        deps.store.set_status(case_id, "extracting")
        policy, _ = deps.policy()
        file_row = deps.store.file_for(case_id)
        pdf = deps.files.load(file_row.storage_path)
        session = deps.gateway.guard.session()
        hints: list[str] = []
        applied: list[dict[str, Any]] = []

        def extractor(masked_text: str) -> ExtractedInvoice | None:
            return deps.gateway.extract_invoice(masked_text, case_id, hints=hints, session=session)

        # Hints need the raw text's GSTINs, so peek once before extraction.
        try:
            from app.ingest.pdf_text import extract_text

            hints, applied = _extraction_hints(deps, extract_text(pdf).text)
        except Exception:
            hints, applied = [], []

        out = run_intake(
            pdf,
            extractor,
            session.mask,
            deps.settings.einvoice_public_key_path,
            policy.min_extraction_confidence,
        )
        inv = out.extracted
        if inv is None:
            failure = out.failure or "extraction failed"
            match = MatchResult(
                exceptions=[
                    ExceptionItem(
                        code=ExceptionCode.EXTRACTION_UNCERTAIN,
                        severity="critical",
                        message="The invoice could not be read: " + failure,
                    )
                ]
            )
            deps.store.save_extracted(case_id, None, {})
            deps.store.save_match(case_id, match)
            return (
                {
                    "extracted": None,
                    "erp_context": None,
                    "match": dump(match),
                    "applied_memory": applied,
                    "errors": [*state.get("errors", []), failure],
                },
                {"result": "failed", "reason": failure, "pii_masked": session.masked_count},
            )

        ctx = deps.repo.context_for(inv, exclude_case_id=case_id)
        deps.store.save_extracted(case_id, inv, _boxes(out.words, inv, out.page_size))
        summary = {
            "template": inv.template,
            "qr": inv.qr_present,
            "qr_verified": inv.qr_verified,
            "lines": len(inv.lines),
            "validation_issues": len(inv.validation_issues),
            "vendor_found": ctx.vendor is not None,
            "candidate_pos": len(ctx.purchase_orders),
            "pii_masked": session.masked_count,
            "hints_applied": [m["id"] for m in applied],
        }
        return (
            {"extracted": dump(inv), "erp_context": dump(ctx), "applied_memory": applied},
            summary,
        )

    return intake
