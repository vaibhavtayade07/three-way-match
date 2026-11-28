"""Pydantic models shared by the domain, the agents and the API.

Money and quantities are ``Decimal``. In JSON they serialise as strings so no float
ever appears on the wire or in the checkpoint store.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AutonomyLevel = Literal["L0", "L1", "L2", "L3"]
FieldSource = Literal["qr", "pdf_text", "llm", "regex", "human"]
Severity = Literal["info", "minor", "major", "critical"]
Role = Literal["ap_clerk", "ap_owner", "auditor"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- policy


class Policy(_Model):
    """Parsed ``policy/ap_policy.yaml``."""

    version: int
    currency: str = "INR"
    price_tolerance_pct: Decimal
    price_tolerance_abs: Decimal
    arithmetic_tolerance_abs: Decimal
    min_extraction_confidence: Decimal
    clerk_approval_limit: Decimal
    hard_cap_amount: Decimal
    duplicate_window_days: int
    critical_exceptions: list[str]


# --------------------------------------------------------------------------- ERP


class Vendor(_Model):
    id: str
    code: str
    legal_name: str
    gstin: str
    state_code: str
    pan: str
    bank_account_number: str
    bank_ifsc: str
    payment_terms_days: int
    is_active: bool = True


class PoLine(_Model):
    line_no: int
    item_code: str
    description: str
    hsn_code: str
    uom: Literal["NOS", "KG", "MTR", "LTR", "SET"]
    qty_ordered: Decimal
    unit_price: Decimal
    gst_rate: Decimal


class PurchaseOrder(_Model):
    po_number: str
    vendor_id: str
    po_date: date
    currency: str = "INR"
    buyer_gstin: str
    ship_to_state_code: str
    status: Literal["open", "partially_received", "closed"]
    lines: list[PoLine]


class GrnLine(_Model):
    po_line_no: int
    item_code: str
    qty_received: Decimal
    qty_accepted: Decimal
    qty_rejected: Decimal
    rejection_reason: str | None = None


class Grn(_Model):
    grn_number: str
    po_number: str
    received_date: date
    warehouse: str
    lines: list[GrnLine]


class PriorInvoice(_Model):
    """A previously posted or in-flight invoice, used for duplicate detection."""

    source: Literal["ledger", "case"]
    reference: str
    vendor_id: str
    invoice_number: str
    invoice_date: date
    grand_total: Decimal


class ErpContext(_Model):
    """Everything the Matcher needs from the ERP for one invoice."""

    vendor: Vendor | None = None
    vendor_resolved_by: Literal["gstin", "po_reference", "none"] = "none"
    gstin_in_master: bool = False
    gstin_vendor_id: str | None = None
    referenced_po_found: bool = False
    referenced_po_vendor_id: str | None = None
    purchase_orders: list[PurchaseOrder] = Field(default_factory=list)
    grns: list[Grn] = Field(default_factory=list)
    # key: "<po_number>#<line_no>" -> qty already invoiced
    already_invoiced: dict[str, Decimal] = Field(default_factory=dict)
    prior_invoices: list[PriorInvoice] = Field(default_factory=list)


# --------------------------------------------------------------------------- extraction


class FieldMeta(_Model):
    source: FieldSource
    confidence: Decimal


class InvoiceLine(_Model):
    line_no: int
    item_code: str | None = None
    description: str
    hsn_code: str
    qty: Decimal
    uom: str
    unit_price: Decimal
    taxable_value: Decimal
    gst_rate: Decimal
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    line_total: Decimal
    source: FieldSource = "pdf_text"
    confidence: Decimal = Decimal("0.99")


class ExtractedInvoice(_Model):
    invoice_number: str
    invoice_date: date
    supplier_gstin: str
    buyer_gstin: str | None = None
    place_of_supply_state_code: str | None = None
    po_reference: str | None = None
    irn: str | None = None
    bank_account_number: str | None = None
    bank_ifsc: str | None = None
    subtotal_taxable: Decimal
    cgst_total: Decimal = Decimal("0")
    sgst_total: Decimal = Decimal("0")
    igst_total: Decimal = Decimal("0")
    round_off: Decimal = Decimal("0")
    grand_total: Decimal
    lines: list[InvoiceLine]
    field_meta: dict[str, FieldMeta] = Field(default_factory=dict)
    template: str | None = None
    qr_present: bool = False
    qr_verified: bool | None = None
    qr_item_count: int | None = None
    # header fields where QR text and PDF text disagreed: field -> {"qr": .., "pdf_text": ..}
    qr_text_mismatches: dict[str, dict[str, str]] = Field(default_factory=dict)
    # deterministic validation issues found after extraction (grounding, structure)
    validation_issues: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- matching


class ExceptionCode(StrEnum):
    PRICE_VARIANCE = "PRICE_VARIANCE"
    QTY_OVER_BILLED = "QTY_OVER_BILLED"
    PARTIAL_DELIVERY = "PARTIAL_DELIVERY"
    REJECTED_GOODS_BILLED = "REJECTED_GOODS_BILLED"
    TAX_RATE_MISMATCH = "TAX_RATE_MISMATCH"
    TAX_SPLIT_ERROR = "TAX_SPLIT_ERROR"
    ARITHMETIC_ERROR = "ARITHMETIC_ERROR"
    QR_TEXT_MISMATCH = "QR_TEXT_MISMATCH"
    UNMATCHED_LINE = "UNMATCHED_LINE"
    MISSING_GRN = "MISSING_GRN"
    MISSING_PO = "MISSING_PO"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    VENDOR_MISMATCH = "VENDOR_MISMATCH"
    BANK_DETAIL_CHANGE = "BANK_DETAIL_CHANGE"
    EXTRACTION_UNCERTAIN = "EXTRACTION_UNCERTAIN"
    AMOUNT_ABOVE_CAP = "AMOUNT_ABOVE_CAP"


class ExceptionItem(_Model):
    code: ExceptionCode
    severity: Severity
    line_no: int | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class Allocation(_Model):
    po_number: str
    po_line_no: int
    grn_number: str
    qty: Decimal


class LineMatch(_Model):
    invoice_line_no: int
    description: str
    po_number: str | None = None
    po_line_no: int | None = None
    item_code: str | None = None
    method: Literal["item_code", "fuzzy", "llm", "memory", "human", "none"] = "none"
    score: Decimal | None = None
    po_qty: Decimal | None = None
    grn_accepted: Decimal | None = None
    grn_rejected: Decimal | None = None
    already_invoiced: Decimal | None = None
    invoiced_qty: Decimal
    po_price: Decimal | None = None
    invoice_price: Decimal
    po_gst_rate: Decimal | None = None
    invoice_gst_rate: Decimal
    status: Literal["ok", "info", "minor", "major", "critical", "unmatched"] = "ok"
    allocations: list[Allocation] = Field(default_factory=list)
    reason: str | None = None


class MatchResult(_Model):
    vendor_id: str | None = None
    po_numbers: list[str] = Field(default_factory=list)
    line_matches: list[LineMatch] = Field(default_factory=list)
    exceptions: list[ExceptionItem] = Field(default_factory=list)
    grand_total: Decimal = Decimal("0")
    applied_memory_ids: list[str] = Field(default_factory=list)

    @property
    def blocking(self) -> list[ExceptionItem]:
        """Exceptions that are not purely informational."""
        return [e for e in self.exceptions if e.severity != "info"]


# --------------------------------------------------------------------------- decision


class DecisionOutcome(StrEnum):
    AUTO_APPROVE = "AUTO_APPROVE"
    APPROVE_WITH_NOTE = "APPROVE_WITH_NOTE"
    HOLD_FOR_REVIEW = "HOLD_FOR_REVIEW"
    REJECT_RECOMMENDED = "REJECT_RECOMMENDED"
    OBSERVED = "OBSERVED"


class Decision(_Model):
    outcome: DecisionOutcome
    auto_execute: bool
    autonomy_level: AutonomyLevel
    rule: str
    reason: str
    required_approver_role: Literal["ap_clerk", "ap_owner"] | None = None
    blocking_codes: list[str] = Field(default_factory=list)
    policy_version: int
    policy_hash: str


# --------------------------------------------------------------------------- memory, writer, human, executor


class MemoryRef(_Model):
    id: str
    kind: Literal["extraction_hint", "description_alias", "tolerance_hint"]
    scope: Literal["vendor", "global"]
    vendor_id: str | None = None
    content: dict[str, Any]


class Writeup(_Model):
    summary: str
    exception_explanations: list[dict[str, str]] = Field(default_factory=list)
    email_draft: str | None = None
    generated_by: Literal["mock", "llm", "fallback"] = "mock"
    prompt_versions: dict[str, str] = Field(default_factory=dict)


class LineOverride(_Model):
    invoice_line_no: int
    po_number: str
    po_line_no: int


class HumanEdits(_Model):
    line_overrides: list[LineOverride] = Field(default_factory=list)
    field_overrides: dict[str, str] = Field(default_factory=dict)


class HumanAction(_Model):
    action: Literal["approve", "reject", "edit"]
    user_email: str
    user_role: Role
    comment: str = ""
    edits: HumanEdits | None = None


class ExecutionResult(_Model):
    posted: bool
    already_posted: bool = False
    idempotency_key: str | None = None
    ledger_entry_id: str | None = None
    payment_status: Literal["released", "held"] | None = None
    due_date: date | None = None
    blocked_reason: str | None = None
    notifications: list[str] = Field(default_factory=list)
