"""Deterministic offline provider (SPEC §15.3). Records every prompt it receives for tests."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from jinja2 import Environment, PackageLoader, StrictUndefined
from pydantic import BaseModel

from app.ingest.template_parser import parse_known_template
from app.llm.schemas import (
    CaseSummaryOut,
    DisambiguationOut,
    ExceptionExplanation,
    FieldConfidence,
    LlmExtraction,
    LlmLine,
    VendorEmailOut,
)

_templates = Environment(
    loader=PackageLoader("app.llm", "templates"),
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
)


class MockProvider:
    name = "mock"
    model = "mock-deterministic-v1"

    def __init__(self) -> None:
        self.received_prompts: list[str] = []

    def invoke(
        self, prompt_name: str, prompt: str, variables: dict[str, Any], schema: type[BaseModel]
    ) -> BaseModel:
        self.received_prompts.append(prompt)
        handler = getattr(self, f"_{prompt_name}")
        result: BaseModel = handler(variables)
        assert isinstance(result, schema)
        return result

    # ---------------------------------------------------------------- handlers
    def _extract_invoice(self, v: dict[str, Any]) -> LlmExtraction:
        inv = parse_known_template(v["document_text"])
        if inv is None:
            return LlmExtraction(document_recognized=False)
        conf = [
            FieldConfidence(field=k, confidence=str(m.confidence))
            for k, m in inv.field_meta.items()
        ]
        return LlmExtraction(
            invoice_number=inv.invoice_number,
            invoice_date=inv.invoice_date.isoformat(),
            supplier_gstin=inv.supplier_gstin,
            buyer_gstin=inv.buyer_gstin,
            place_of_supply_state_code=inv.place_of_supply_state_code,
            po_reference=inv.po_reference,
            irn=inv.irn,
            subtotal_taxable=str(inv.subtotal_taxable),
            cgst_total=str(inv.cgst_total),
            sgst_total=str(inv.sgst_total),
            igst_total=str(inv.igst_total),
            round_off=str(inv.round_off),
            grand_total=str(inv.grand_total),
            lines=[
                LlmLine(
                    line_no=ln.line_no,
                    item_code=ln.item_code,
                    description=ln.description,
                    hsn_code=ln.hsn_code,
                    qty=str(ln.qty),
                    uom=ln.uom,
                    unit_price=str(ln.unit_price),
                    taxable_value=str(ln.taxable_value),
                    gst_rate=str(ln.gst_rate),
                    cgst_amount=str(ln.cgst_amount),
                    sgst_amount=str(ln.sgst_amount),
                    igst_amount=str(ln.igst_amount),
                    line_total=str(ln.line_total),
                    confidence=str(ln.confidence),
                )
                for ln in inv.lines
            ],
            field_confidence=conf,
        )

    def _disambiguate_line(self, v: dict[str, Any]) -> DisambiguationOut:
        cands = v["candidates"]
        if not cands:
            return DisambiguationOut(candidate_key=None, confidence="0", reason="no candidates")
        best = max(cands, key=lambda c: Decimal(c["score"]))
        return DisambiguationOut(
            candidate_key=best["key"],
            confidence=str((Decimal(best["score"]) / 100).quantize(Decimal("0.01"))),
            reason="highest fuzzy score (mock)",
        )

    def _write_case_summary(self, v: dict[str, Any]) -> CaseSummaryOut:
        ctx = v["context"]
        summary = _templates.get_template("case_summary.j2").render(**ctx).strip()
        explanations = [
            ExceptionExplanation(
                code=e["code"],
                line_no=str(e.get("line_no") or ""),
                text=_templates.get_template("explanation.j2").render(e=e).strip(),
            )
            for e in ctx["exceptions"]
        ]
        return CaseSummaryOut(summary=summary, explanations=explanations)

    def _write_vendor_email(self, v: dict[str, Any]) -> VendorEmailOut:
        ctx = v["context"]
        body = _templates.get_template("vendor_email.j2").render(**ctx).strip()
        return VendorEmailOut(subject=f"Query on invoice {ctx['invoice_number']}", body=body)
