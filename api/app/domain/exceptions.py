"""Header-level exception rules from SPEC §7. Each rule is a small pure function."""

from __future__ import annotations

from decimal import Decimal

from app.domain.gstin import is_valid_gstin
from app.domain.normalize import normalize_invoice_number
from app.domain.validation import check_arithmetic
from app.schemas.models import (
    ErpContext,
    ExceptionCode,
    ExceptionItem,
    ExtractedInvoice,
    Policy,
    PurchaseOrder,
)

SEVERITY_ORDER = {"info": 0, "minor": 1, "major": 2, "critical": 3}


def rule_extraction_uncertain(invoice: ExtractedInvoice) -> ExceptionItem | None:
    """EXTRACTION_UNCERTAIN when deterministic validation of the extraction failed."""
    if not invoice.validation_issues:
        return None
    return ExceptionItem(
        code=ExceptionCode.EXTRACTION_UNCERTAIN,
        severity="critical",
        message="Extracted data could not be verified; a human must check the document.",
        details={"issues": invoice.validation_issues},
    )


def rule_qr_text_mismatch(invoice: ExtractedInvoice) -> ExceptionItem | None:
    """QR_TEXT_MISMATCH when the signed QR header disagrees with the printed text."""
    if not invoice.qr_text_mismatches:
        return None
    fields = ", ".join(sorted(invoice.qr_text_mismatches))
    return ExceptionItem(
        code=ExceptionCode.QR_TEXT_MISMATCH,
        severity="major",
        message=f"E-invoice QR disagrees with printed text on: {fields}.",
        details={"fields": invoice.qr_text_mismatches},
    )


def rule_vendor_mismatch(invoice: ExtractedInvoice, ctx: ErpContext) -> ExceptionItem | None:
    """VENDOR_MISMATCH: bad checksum, GSTIN not in master, or GSTIN ≠ PO vendor's GSTIN."""
    reasons: list[str] = []
    if not is_valid_gstin(invoice.supplier_gstin):
        reasons.append("supplier GSTIN fails the checksum/format check")
    elif not ctx.gstin_in_master:
        reasons.append("supplier GSTIN is not in the vendor master")
    if (
        ctx.referenced_po_found
        and ctx.referenced_po_vendor_id is not None
        and ctx.gstin_vendor_id is not None
        and ctx.referenced_po_vendor_id != ctx.gstin_vendor_id
    ):
        reasons.append("referenced PO belongs to a different vendor than the invoice GSTIN")
    if (
        ctx.vendor is not None
        and ctx.gstin_in_master
        and ctx.vendor.gstin != invoice.supplier_gstin
    ):
        reasons.append("supplier GSTIN differs from the PO vendor's GSTIN")
    if not reasons:
        return None
    return ExceptionItem(
        code=ExceptionCode.VENDOR_MISMATCH,
        severity="critical",
        message="Supplier identity does not match the vendor master: " + "; ".join(reasons) + ".",
        details={"supplier_gstin": invoice.supplier_gstin, "reasons": reasons},
    )


def rule_bank_detail_change(invoice: ExtractedInvoice, ctx: ErpContext) -> ExceptionItem | None:
    """BANK_DETAIL_CHANGE when invoice bank account or IFSC differs from vendor master.

    Values are compared deterministically and never placed in the message or details,
    so they cannot leak into an LLM prompt or a log line.
    """
    vendor = ctx.vendor
    if vendor is None:
        return None
    changed: list[str] = []
    if invoice.bank_account_number and invoice.bank_account_number != vendor.bank_account_number:
        changed.append("bank account number")
    if invoice.bank_ifsc and invoice.bank_ifsc != vendor.bank_ifsc:
        changed.append("IFSC")
    if not changed:
        return None
    return ExceptionItem(
        code=ExceptionCode.BANK_DETAIL_CHANGE,
        severity="critical",
        message="Bank details on the invoice differ from the vendor master ("
        + ", ".join(changed)
        + "). Possible payment-diversion fraud; verify with the vendor by phone.",
        details={"changed_fields": changed},
    )


def rule_duplicate(
    invoice: ExtractedInvoice, ctx: ErpContext, window_days: int
) -> ExceptionItem | None:
    """DUPLICATE_INVOICE: same vendor + normalised number, or same total within the window."""
    vendor = ctx.vendor
    if vendor is None:
        return None
    number = normalize_invoice_number(invoice.invoice_number)
    for prior in ctx.prior_invoices:
        if prior.vendor_id != vendor.id:
            continue
        same_number = normalize_invoice_number(prior.invoice_number) == number
        near_date = abs((prior.invoice_date - invoice.invoice_date).days) <= window_days
        same_total = prior.grand_total == invoice.grand_total
        if same_number or (same_total and near_date):
            basis = "same invoice number" if same_number else "same amount within window"
            return ExceptionItem(
                code=ExceptionCode.DUPLICATE_INVOICE,
                severity="critical",
                message=f"Possible duplicate of {prior.source} {prior.reference} ({basis}).",
                details={
                    "basis": basis,
                    "prior_reference": prior.reference,
                    "prior_invoice_number": prior.invoice_number,
                    "prior_invoice_date": prior.invoice_date.isoformat(),
                    "prior_grand_total": str(prior.grand_total),
                },
            )
    return None


def rule_amount_above_cap(invoice: ExtractedInvoice, policy: Policy) -> ExceptionItem | None:
    """AMOUNT_ABOVE_CAP when the grand total exceeds the policy hard cap."""
    if invoice.grand_total <= policy.hard_cap_amount:
        return None
    return ExceptionItem(
        code=ExceptionCode.AMOUNT_ABOVE_CAP,
        severity="critical",
        message=f"Grand total exceeds the hard cap of ₹{policy.hard_cap_amount}.",
        details={"grand_total": str(invoice.grand_total), "cap": str(policy.hard_cap_amount)},
    )


def rule_tax_split(
    invoice: ExtractedInvoice, purchase_orders: list[PurchaseOrder]
) -> ExceptionItem | None:
    """TAX_SPLIT_ERROR: CGST/SGST on inter-state supply, or IGST on intra-state supply."""
    supplier_state = invoice.supplier_gstin[:2]
    pos = invoice.place_of_supply_state_code or (
        purchase_orders[0].ship_to_state_code if purchase_orders else None
    )
    if not pos:
        return None
    intra = supplier_state == pos
    bad_lines = [
        ln.line_no
        for ln in invoice.lines
        if (intra and ln.igst_amount != 0) or (not intra and (ln.cgst_amount or ln.sgst_amount))
    ]
    if not bad_lines:
        return None
    expected = "CGST + SGST" if intra else "IGST"
    return ExceptionItem(
        code=ExceptionCode.TAX_SPLIT_ERROR,
        severity="major",
        message=f"Supply is {'intra' if intra else 'inter'}-state, so {expected} applies; "
        f"lines {bad_lines} use the wrong tax type.",
        details={"supplier_state": supplier_state, "place_of_supply": pos, "lines": bad_lines},
    )


def rule_arithmetic(invoice: ExtractedInvoice, tolerance: Decimal) -> ExceptionItem | None:
    """ARITHMETIC_ERROR (minor if total difference ≤ tolerance)."""
    return check_arithmetic(invoice, tolerance)


def worst_severity(items: list[ExceptionItem]) -> str | None:
    """Highest severity among items, or None."""
    if not items:
        return None
    return max(items, key=lambda e: SEVERITY_ORDER[e.severity]).severity
