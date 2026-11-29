"""Deterministic re-validation of extracted invoices (SPEC §4.2).

Two kinds of problems are separated here:

* **Extraction problems** (``validate_extraction``): missing required fields, low
  confidence, numbers that do not appear in the source text (ungrounded), QR item
  count disagreeing with the line count. These mean we cannot trust what was read,
  so they raise ``EXTRACTION_UNCERTAIN``.
* **Supplier arithmetic problems** (``check_arithmetic``): every number was read
  faithfully, but the supplier's own sums do not reconcile. These raise
  ``ARITHMETIC_ERROR``.
"""

from __future__ import annotations

import re
from decimal import Decimal

from app.domain.gst import acceptable_halves, tax_amount, taxable_value
from app.domain.money import ZERO, q2
from app.schemas.models import ExceptionCode, ExceptionItem, ExtractedInvoice

REQUIRED_HEADER_FIELDS = ("invoice_number", "invoice_date", "supplier_gstin", "grand_total")
ONE_RUPEE = Decimal("1.00")


def _number_variants(value: Decimal) -> set[str]:
    """Textual forms a number might take on an invoice once commas are removed."""
    v = abs(value)
    variants = {f"{q2(v):.2f}", f"{v.normalize():f}"}
    if v == v.to_integral_value():
        variants.add(str(int(v)))
        variants.add(f"{int(v)}.000")
    return variants


def _grounded(value: Decimal, haystack: str) -> bool:
    return any(
        re.search(rf"(?<![\d.]){re.escape(s)}(?![\d])", haystack) for s in _number_variants(value)
    )


def validate_extraction(
    invoice: ExtractedInvoice,
    source_text: str | None,
    min_confidence: Decimal,
) -> list[str]:
    """Return a list of human-readable extraction issues (empty list = trustworthy)."""
    issues: list[str] = []
    for name in REQUIRED_HEADER_FIELDS:
        if not getattr(invoice, name, None):
            issues.append(f"required field '{name}' is missing")
    if not invoice.lines:
        issues.append("no invoice lines were extracted")

    # SPEC §7: confidence gates the REQUIRED fields (and every line). Optional fields such as
    # tax totals are still checked by grounding and arithmetic below.
    for name, meta in invoice.field_meta.items():
        if name in REQUIRED_HEADER_FIELDS and meta.confidence < min_confidence:
            issues.append(f"field '{name}' confidence {meta.confidence} < {min_confidence}")
    for line in invoice.lines:
        if line.confidence < min_confidence:
            issues.append(f"line {line.line_no} confidence {line.confidence} < {min_confidence}")

    if invoice.qr_item_count is not None and invoice.qr_item_count != len(invoice.lines):
        issues.append(
            f"QR says {invoice.qr_item_count} items but {len(invoice.lines)} lines were extracted"
        )

    if source_text:
        haystack = source_text.replace(",", "")
        header_numbers = {
            "subtotal_taxable": invoice.subtotal_taxable,
            "grand_total": invoice.grand_total,
            "cgst_total": invoice.cgst_total,
            "sgst_total": invoice.sgst_total,
            "igst_total": invoice.igst_total,
        }
        for name, value in header_numbers.items():
            if value != ZERO and not _grounded(value, haystack):
                issues.append(f"'{name}' value {value} does not appear in the document text")
        for line in invoice.lines:
            for name in ("qty", "unit_price", "taxable_value", "line_total"):
                value = getattr(line, name)
                if value != ZERO and not _grounded(value, haystack):
                    issues.append(f"line {line.line_no} '{name}' {value} not found in document")
    return issues


def check_arithmetic(invoice: ExtractedInvoice, tolerance: Decimal) -> ExceptionItem | None:
    """Recompute line and header totals; return ARITHMETIC_ERROR if they do not reconcile."""
    diffs: list[dict[str, str]] = []

    def record(where: str, expected: Decimal, actual: Decimal) -> None:
        if expected != actual:
            diffs.append({"where": where, "expected": str(expected), "actual": str(actual)})

    for line in invoice.lines:
        tag = f"line {line.line_no}"
        record(f"{tag} taxable_value", taxable_value(line.qty, line.unit_price), line.taxable_value)
        if line.igst_amount != ZERO:
            record(f"{tag} igst", tax_amount(line.taxable_value, line.gst_rate), line.igst_amount)
        halves = acceptable_halves(line.taxable_value, line.gst_rate)
        for name in ("cgst_amount", "sgst_amount"):
            amount: Decimal = getattr(line, name)
            if amount != ZERO and amount not in halves:
                record(f"{tag} {name}", min(halves), amount)
        computed_total = line.taxable_value + line.cgst_amount + line.sgst_amount + line.igst_amount
        record(f"{tag} line_total", computed_total, line.line_total)

    record(
        "subtotal_taxable",
        sum((ln.taxable_value for ln in invoice.lines), ZERO),
        invoice.subtotal_taxable,
    )
    record("cgst_total", sum((ln.cgst_amount for ln in invoice.lines), ZERO), invoice.cgst_total)
    record("sgst_total", sum((ln.sgst_amount for ln in invoice.lines), ZERO), invoice.sgst_total)
    record("igst_total", sum((ln.igst_amount for ln in invoice.lines), ZERO), invoice.igst_total)
    header_total = (
        invoice.subtotal_taxable
        + invoice.cgst_total
        + invoice.sgst_total
        + invoice.igst_total
        + invoice.round_off
    )
    record("grand_total", header_total, invoice.grand_total)
    if abs(invoice.round_off) > ONE_RUPEE:
        diffs.append(
            {"where": "round_off", "expected": "within ±1.00", "actual": str(invoice.round_off)}
        )

    if not diffs:
        return None
    total_diff = sum(
        (
            abs(Decimal(d["expected"]) - Decimal(d["actual"]))
            for d in diffs
            if d["where"] != "round_off"
        ),
        ZERO,
    )
    if any(d["where"] == "round_off" for d in diffs):
        total_diff += abs(invoice.round_off)
    severity = "minor" if total_diff <= tolerance else "major"
    return ExceptionItem(
        code=ExceptionCode.ARITHMETIC_ERROR,
        severity=severity,
        message=f"Invoice totals do not reconcile (total difference ₹{q2(total_diff)}).",
        details={"differences": diffs, "total_difference": str(q2(total_diff))},
    )
