"""Deterministic intake pipeline: text → bank regex → QR → masked extraction → merge → validate."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

import jwt

from app.domain.validation import validate_extraction
from app.ingest.bank import extract_bank_details
from app.ingest.einvoice_jwt import EInvoiceQr, decode_einvoice
from app.ingest.pdf_text import WordBox, extract_text
from app.ingest.qr import decode_qr_texts
from app.schemas.models import ExtractedInvoice, FieldMeta

Extractor = Callable[[str], ExtractedInvoice | None]
Masker = Callable[[str], str]


@dataclass
class IntakeOutput:
    extracted: ExtractedInvoice | None
    raw_text: str = ""
    words: list[WordBox] = field(default_factory=list)
    page_size: tuple[float, float] = (0.0, 0.0)
    failure: str | None = None
    qr: EInvoiceQr | None = None


def _merge_qr(inv: ExtractedInvoice, qr: EInvoiceQr) -> None:
    """QR header values take precedence; disagreements are recorded for QR_TEXT_MISMATCH."""
    pairs: dict[str, tuple[str, str | None]] = {
        "supplier_gstin": (qr.seller_gstin, inv.supplier_gstin),
        "buyer_gstin": (qr.buyer_gstin, inv.buyer_gstin),
        "invoice_number": (qr.doc_no, inv.invoice_number),
        "invoice_date": (qr.doc_date.isoformat(), inv.invoice_date.isoformat()),
        "grand_total": (str(qr.total_value), str(inv.grand_total)),
        "irn": (qr.irn, inv.irn),
    }
    for name, (qr_value, text_value) in pairs.items():
        if text_value is not None and name == "grand_total":
            differs = Decimal(qr_value) != Decimal(text_value)
        else:
            differs = text_value is not None and qr_value != text_value
        if differs:
            inv.qr_text_mismatches[name] = {"qr": qr_value, "pdf_text": str(text_value)}
    inv.supplier_gstin = qr.seller_gstin
    inv.buyer_gstin = qr.buyer_gstin
    inv.invoice_number = qr.doc_no
    inv.invoice_date = qr.doc_date
    inv.grand_total = qr.total_value
    inv.irn = qr.irn
    for name in pairs:
        inv.field_meta[name] = FieldMeta(source="qr", confidence=Decimal("1.00"))
    inv.qr_present = True
    inv.qr_verified = qr.verified
    inv.qr_item_count = qr.item_count


def run_intake(
    pdf_bytes: bytes,
    extractor: Extractor,
    mask: Masker,
    public_key_path: str | None,
    min_confidence: Decimal,
) -> IntakeOutput:
    """Run the full deterministic intake. Never raises for bad documents; sets ``failure``."""
    try:
        pdf = extract_text(pdf_bytes)
    except Exception as exc:  # unreadable/scanned PDF → human review
        return IntakeOutput(extracted=None, failure=f"could not read PDF text: {exc}")

    account, ifsc = extract_bank_details(pdf.text)
    qr: EInvoiceQr | None = None
    qr_issue: str | None = None
    try:
        for token in decode_qr_texts(pdf_bytes):
            qr = decode_einvoice(token, public_key_path)
            if qr is not None:
                break
    except jwt.InvalidSignatureError:
        qr_issue = "e-invoice QR signature is INVALID (possible tampering)"
    except Exception as exc:
        qr_issue = f"e-invoice QR could not be decoded: {exc}"

    extracted = extractor(mask(pdf.text))
    out = IntakeOutput(
        extracted=extracted,
        raw_text=pdf.text,
        words=pdf.words,
        page_size=(pdf.width, pdf.height),
        qr=qr,
    )
    if extracted is None:
        out.failure = (
            "the document could not be read (in mock mode only the sample invoice layouts are "
            "supported; with an LLM, the model returned nothing usable)"
        )
        return out

    extracted.bank_account_number = account
    extracted.bank_ifsc = ifsc
    if account:
        extracted.field_meta["bank_account_number"] = FieldMeta(
            source="regex", confidence=Decimal("1.00")
        )
    if ifsc:
        extracted.field_meta["bank_ifsc"] = FieldMeta(source="regex", confidence=Decimal("1.00"))
    if qr is not None:
        _merge_qr(extracted, qr)
    issues = validate_extraction(extracted, pdf.text, min_confidence)
    if qr_issue:
        issues.append(qr_issue)
    extracted.validation_issues = issues
    return out
