"""Rule-based parser for the four known supplier invoice layouts (mock extraction, SPEC §15.3).

It works on PII-masked text, so it never needs bank details, PAN or contact data. Bank
details are filled in separately from the pre-masking regex pass.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.domain.money import to_decimal
from app.schemas.models import ExtractedInvoice, FieldMeta, InvoiceLine

KNOWN_CONFIDENCE = Decimal("0.99")
NUM = r"-?[\d,]+\.\d{2}"
QTY = r"\d+(?:\.\d+)?"
UOM = r"(NOS|KG|MTR|LTR|SET)"
RATE = r"(\d+(?:\.\d+)?)%"
CODE = r"[A-Z]{3}-[A-Z0-9]{4}"
HSN = r"\d{4,8}"


@dataclass(frozen=True)
class Layout:
    name: str
    marker: re.Pattern[str]
    header: dict[str, str]
    date_formats: tuple[str, ...]
    row: re.Pattern[str]
    # group index for each line field in ``row``
    groups: dict[str, int]
    totals: dict[str, str]


def _line_end(label: str) -> str:
    return rf"{label}\s*([^\n]+?)\s*$"


LAYOUTS: list[Layout] = [
    Layout(
        name="C",
        marker=re.compile(r"Tax Invoice \(e-Invoice\)"),
        header={
            "invoice_number": _line_end(r"Doc No:"),
            "invoice_date": r"Doc Date:\s*(\d{4}-\d{2}-\d{2})",
            "po_reference": r"Purchase Order:\s*(\S+)",
            "supplier_gstin": r"Seller GSTIN:\s*([0-9A-Z]{15})",
            "buyer_gstin": r"Buyer GSTIN:\s*([0-9A-Z]{15})",
            "place_of_supply_state_code": r"Place of Supply:\s*(\d{2})",
            "irn": r"IRN:\s*([0-9a-f]{64})",
        },
        date_formats=("%Y-%m-%d",),
        row=re.compile(
            rf"^(\d+)\s+({HSN})\s+(.+?)\s+(?:({CODE})\s+)?{UOM}\s+({QTY})\s+({NUM})\s+({NUM})\s+"
            rf"{RATE}\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})$"
        ),
        groups={
            "line_no": 1,
            "hsn_code": 2,
            "description": 3,
            "item_code": 4,
            "uom": 5,
            "qty": 6,
            "unit_price": 7,
            "taxable_value": 8,
            "gst_rate": 9,
            "igst_amount": 10,
            "cgst_amount": 11,
            "sgst_amount": 12,
            "line_total": 13,
        },
        totals={
            "subtotal_taxable": "Total Taxable Value",
            "cgst_total": "CGST",
            "sgst_total": "SGST",
            "igst_total": "IGST",
            "round_off": "Round Off",
            "grand_total": "Total Invoice Value",
        },
    ),
    Layout(
        name="A",
        marker=re.compile(r"TAX INVOICE"),
        header={
            "invoice_number": _line_end(r"Invoice No:"),
            "invoice_date": r"Invoice Date:\s*(\d{2}/\d{2}/\d{4})",
            "po_reference": r"PO Ref:\s*(\S+)",
            "supplier_gstin": r"(?<!Buyer )GSTIN:\s*([0-9A-Z]{15})",
            "buyer_gstin": r"Buyer GSTIN:\s*([0-9A-Z]{15})",
            "place_of_supply_state_code": r"Place of Supply:\s*(\d{2})",
            "irn": r"IRN:\s*([0-9a-f]{64})",
        },
        date_formats=("%d/%m/%Y",),
        row=re.compile(
            rf"^(\d+)\s+(?:({CODE})\s+)?(.+?)\s+({HSN})\s+({QTY})\s+{UOM}\s+({NUM})\s+({NUM})\s+"
            rf"{RATE}\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})$"
        ),
        groups={
            "line_no": 1,
            "item_code": 2,
            "description": 3,
            "hsn_code": 4,
            "qty": 5,
            "uom": 6,
            "unit_price": 7,
            "taxable_value": 8,
            "gst_rate": 9,
            "cgst_amount": 10,
            "sgst_amount": 11,
            "igst_amount": 12,
            "line_total": 13,
        },
        totals={
            "subtotal_taxable": "Sub Total",
            "cgst_total": "Total CGST",
            "sgst_total": "Total SGST",
            "igst_total": "Total IGST",
            "round_off": "Round Off",
            "grand_total": "Grand Total",
        },
    ),
    Layout(
        name="B",
        marker=re.compile(r"Bill No\."),
        header={
            "invoice_number": _line_end(r"Bill No\."),
            "invoice_date": r"Dated\s*(\d{2}-\d{2}-\d{4})",
            "po_reference": r"Your Order No\.\s*(\S+)",
            "supplier_gstin": r"Our GSTIN\s*([0-9A-Z]{15})",
            "buyer_gstin": r"Customer GSTIN\s*([0-9A-Z]{15})",
            "place_of_supply_state_code": r"Place of Supply\s*(\d{2})",
            "irn": r"IRN\s*([0-9a-f]{64})",
        },
        date_formats=("%d-%m-%Y",),
        row=re.compile(
            rf"^(\d+)\s+(.+?)\s+({HSN})\s+({QTY})\s+{UOM}\s+({NUM})\s+{RATE}\s+({NUM})\s+({NUM})\s+"
            rf"({NUM})\s+({NUM})\s+({NUM})$"
        ),
        groups={
            "line_no": 1,
            "description": 2,
            "hsn_code": 3,
            "qty": 4,
            "uom": 5,
            "unit_price": 6,
            "gst_rate": 7,
            "taxable_value": 8,
            "cgst_amount": 9,
            "sgst_amount": 10,
            "igst_amount": 11,
            "line_total": 12,
        },
        totals={
            "subtotal_taxable": "Taxable Amount",
            "cgst_total": "CGST Total",
            "sgst_total": "SGST Total",
            "igst_total": "IGST Total",
            "round_off": "Rounding",
            "grand_total": "Amount Payable",
        },
    ),
    Layout(
        name="D",
        marker=re.compile(r"Invoice #"),
        header={
            "invoice_number": _line_end(r"Invoice #"),
            "invoice_date": r"Date:\s*(\d{2}-[A-Za-z]{3}-\d{4})",
            "po_reference": r"P\.O\. Number:\s*(\S+)",
            "supplier_gstin": r"GSTIN \(Supplier\):\s*([0-9A-Z]{15})",
            "buyer_gstin": r"GSTIN \(Recipient\):\s*([0-9A-Z]{15})",
            "place_of_supply_state_code": r"Supply State:\s*(\d{2})",
            "irn": r"IRN:\s*([0-9a-f]{64})",
        },
        date_formats=("%d-%b-%Y",),
        row=re.compile(
            rf"^(\d+)\s+(.+?)\s+({QTY})\s+{UOM}\s+({NUM})\s+({HSN})\s+{RATE}\s+({NUM})\s+({NUM})\s+"
            rf"({NUM})\s+({NUM})\s+({NUM})$"
        ),
        groups={
            "line_no": 1,
            "description": 2,
            "qty": 3,
            "uom": 4,
            "unit_price": 5,
            "hsn_code": 6,
            "gst_rate": 7,
            "taxable_value": 8,
            "cgst_amount": 9,
            "sgst_amount": 10,
            "igst_amount": 11,
            "line_total": 12,
        },
        totals={
            "subtotal_taxable": "Net",
            "cgst_total": "CGST",
            "sgst_total": "SGST",
            "igst_total": "IGST",
            "round_off": "Round-off",
            "grand_total": r"Total Due \(INR\)",
        },
    ),
]

REQUIRED = ("invoice_number", "invoice_date", "supplier_gstin", "subtotal_taxable", "grand_total")


def detect_layout(text: str) -> Layout | None:
    """Return the first known layout whose marker appears in the text."""
    for layout in LAYOUTS:
        if layout.marker.search(text):
            return layout
    return None


def _date(value: str, formats: tuple[str, ...]) -> date:
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"bad date {value!r}")


def parse_known_template(text: str) -> ExtractedInvoice | None:
    """Parse text from a known layout. Returns None when the layout is unknown or broken."""
    layout = detect_layout(text)
    if layout is None:
        return None
    meta: dict[str, FieldMeta] = {}
    header: dict[str, object] = {}
    for name, pattern in layout.header.items():
        m = re.search(pattern, text, re.MULTILINE)
        if m:
            header[name] = m.group(1).strip()
            meta[name] = FieldMeta(source="pdf_text", confidence=KNOWN_CONFIDENCE)
    for name, label in layout.totals.items():
        m = re.search(rf"(?:^|\s){label}:\s*({NUM})", text, re.MULTILINE)
        if m:
            header[name] = to_decimal(m.group(1))
            meta[name] = FieldMeta(source="pdf_text", confidence=KNOWN_CONFIDENCE)

    lines: list[InvoiceLine] = []
    for raw in text.splitlines():
        m = layout.row.match(raw.strip())
        if not m:
            continue
        g = layout.groups
        code_idx = g.get("item_code")
        lines.append(
            InvoiceLine(
                line_no=int(m.group(g["line_no"])),
                item_code=m.group(code_idx) if code_idx and m.group(code_idx) else None,
                description=m.group(g["description"]).strip(),
                hsn_code=m.group(g["hsn_code"]),
                qty=to_decimal(m.group(g["qty"])),
                uom=m.group(g["uom"]),
                unit_price=to_decimal(m.group(g["unit_price"])),
                taxable_value=to_decimal(m.group(g["taxable_value"])),
                gst_rate=to_decimal(m.group(g["gst_rate"])),
                cgst_amount=to_decimal(m.group(g["cgst_amount"])),
                sgst_amount=to_decimal(m.group(g["sgst_amount"])),
                igst_amount=to_decimal(m.group(g["igst_amount"])),
                line_total=to_decimal(m.group(g["line_total"])),
                source="pdf_text",
                confidence=KNOWN_CONFIDENCE,
            )
        )

    if any(name not in header for name in REQUIRED):
        return None
    try:
        invoice_date = _date(str(header["invoice_date"]), layout.date_formats)
    except ValueError:
        return None
    return ExtractedInvoice(
        invoice_number=str(header["invoice_number"]),
        invoice_date=invoice_date,
        supplier_gstin=str(header["supplier_gstin"]),
        buyer_gstin=str(header["buyer_gstin"]) if "buyer_gstin" in header else None,
        place_of_supply_state_code=str(header.get("place_of_supply_state_code") or "") or None,
        po_reference=str(header["po_reference"]) if "po_reference" in header else None,
        irn=str(header["irn"]) if "irn" in header else None,
        subtotal_taxable=header["subtotal_taxable"],
        cgst_total=header.get("cgst_total", Decimal("0")),
        sgst_total=header.get("sgst_total", Decimal("0")),
        igst_total=header.get("igst_total", Decimal("0")),
        round_off=header.get("round_off", Decimal("0")),
        grand_total=header["grand_total"],
        lines=lines,
        field_meta=meta,
        template=layout.name,
    )
