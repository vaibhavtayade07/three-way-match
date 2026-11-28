"""Structured-output schemas for LLM calls. Every number is a string: no float can come back."""

from __future__ import annotations

from pydantic import BaseModel, Field


class FieldConfidence(BaseModel):
    field: str
    confidence: str


class LlmLine(BaseModel):
    line_no: int
    item_code: str | None = None
    description: str
    hsn_code: str
    qty: str
    uom: str
    unit_price: str
    taxable_value: str
    gst_rate: str
    cgst_amount: str = "0"
    sgst_amount: str = "0"
    igst_amount: str = "0"
    line_total: str
    confidence: str = "0.5"


class LlmExtraction(BaseModel):
    document_recognized: bool = True
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    place_of_supply_state_code: str | None = None
    po_reference: str | None = None
    irn: str | None = None
    subtotal_taxable: str | None = None
    cgst_total: str = "0"
    sgst_total: str = "0"
    igst_total: str = "0"
    round_off: str = "0"
    grand_total: str | None = None
    lines: list[LlmLine] = Field(default_factory=list)
    field_confidence: list[FieldConfidence] = Field(default_factory=list)


class DisambiguationOut(BaseModel):
    candidate_key: str | None = None
    confidence: str = "0"
    reason: str = ""


class ExceptionExplanation(BaseModel):
    code: str
    line_no: str = ""
    text: str


class CaseSummaryOut(BaseModel):
    summary: str
    explanations: list[ExceptionExplanation] = Field(default_factory=list)


class VendorEmailOut(BaseModel):
    subject: str
    body: str
