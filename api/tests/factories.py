"""Small builders for domain objects used across unit tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from app.domain.gst import split_tax, taxable_value
from app.domain.gstin import gstin_check_char
from app.domain.policy import parse_policy
from app.schemas.models import (
    ErpContext,
    ExtractedInvoice,
    Grn,
    GrnLine,
    InvoiceLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Vendor,
)

REPO = Path(__file__).resolve().parents[2]
D = Decimal


def gstin(state: str, pan: str = "ABCDE1234F") -> str:
    first = f"{state}{pan}1Z"
    return first + gstin_check_char(first)


VENDOR_GSTIN = gstin("27", "AAPCK1234K")
BUYER_GSTIN = gstin("27", "AABCS9999Q")


def policy():  # type: ignore[no-untyped-def]
    return parse_policy((REPO / "policy" / "ap_policy.yaml").read_text(encoding="utf-8"))


def vendor(**kw: object) -> Vendor:
    base = dict(
        id="v1",
        code="V-1001",
        legal_name="Kulkarni Fasteners Pvt Ltd",
        gstin=VENDOR_GSTIN,
        state_code="27",
        pan="AAPCK1234K",
        bank_account_number="123456789012",
        bank_ifsc="HDFC0001234",
        payment_terms_days=30,
    )
    base.update(kw)
    return Vendor(**base)  # type: ignore[arg-type]


def po(lines: list[PoLine] | None = None, **kw: object) -> PurchaseOrder:
    base = dict(
        po_number="PO-1",
        vendor_id="v1",
        po_date=date(2026, 9, 1),
        buyer_gstin=BUYER_GSTIN,
        ship_to_state_code="27",
        status="open",
        lines=lines
        or [
            PoLine(
                line_no=1,
                item_code="BLT-0840",
                description="Hex Bolt M8x40 Zinc Plated",
                hsn_code="73181500",
                uom="NOS",
                qty_ordered=D("1000"),
                unit_price=D("6.50"),
                gst_rate=D("18"),
            ),
            PoLine(
                line_no=2,
                item_code="NUT-0800",
                description="Hex Nut M8 Grade 8",
                hsn_code="73181600",
                uom="NOS",
                qty_ordered=D("1000"),
                unit_price=D("1.80"),
                gst_rate=D("18"),
            ),
        ],
    )
    base.update(kw)
    return PurchaseOrder(**base)  # type: ignore[arg-type]


def grn_for(
    p: PurchaseOrder,
    fraction: Decimal = D("1"),
    rejected: dict[int, Decimal] | None = None,
    number: str = "GRN-1",
) -> Grn:
    rej = rejected or {}
    return Grn(
        grn_number=number,
        po_number=p.po_number,
        received_date=date(2026, 9, 10),
        warehouse="WH1",
        lines=[
            GrnLine(
                po_line_no=pl.line_no,
                item_code=pl.item_code,
                qty_received=(pl.qty_ordered * fraction),
                qty_accepted=(pl.qty_ordered * fraction) - rej.get(pl.line_no, D("0")),
                qty_rejected=rej.get(pl.line_no, D("0")),
            )
            for pl in p.lines
        ],
    )


def inv_line(
    n: int,
    desc: str,
    hsn: str,
    qty: str,
    price: str,
    rate: str = "18",
    intra: bool = True,
    code: str | None = None,
    uom: str = "NOS",
) -> InvoiceLine:
    tv = taxable_value(D(qty), D(price))
    tax = split_tax(tv, D(rate), intra)
    return InvoiceLine(
        line_no=n,
        item_code=code,
        description=desc,
        hsn_code=hsn,
        qty=D(qty),
        uom=uom,
        unit_price=D(price),
        taxable_value=tv,
        gst_rate=D(rate),
        cgst_amount=tax.cgst,
        sgst_amount=tax.sgst,
        igst_amount=tax.igst,
        line_total=tv + tax.total,
    )


def invoice(lines: list[InvoiceLine] | None = None, **kw: object) -> ExtractedInvoice:
    lines = lines or [
        inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "1000", "6.50", code="BLT-0840"),
        inv_line(2, "Hex Nut M8 Grade 8", "73181600", "1000", "1.80", code="NUT-0800"),
    ]
    sub = sum((ln.taxable_value for ln in lines), D("0"))
    cg = sum((ln.cgst_amount for ln in lines), D("0"))
    sg = sum((ln.sgst_amount for ln in lines), D("0"))
    ig = sum((ln.igst_amount for ln in lines), D("0"))
    base = dict(
        invoice_number="KF/26-27/0042",
        invoice_date=date(2026, 11, 5),
        supplier_gstin=VENDOR_GSTIN,
        buyer_gstin=BUYER_GSTIN,
        place_of_supply_state_code="27",
        po_reference="PO-1",
        subtotal_taxable=sub,
        cgst_total=cg,
        sgst_total=sg,
        igst_total=ig,
        round_off=D("0"),
        grand_total=sub + cg + sg + ig,
        lines=lines,
    )
    base.update(kw)
    return ExtractedInvoice(**base)  # type: ignore[arg-type]


def context(
    p: PurchaseOrder | None = None,
    grns: list[Grn] | None = None,
    v: Vendor | None = None,
    **kw: object,
) -> ErpContext:
    p = p or po()
    v = v or vendor()
    base = dict(
        vendor=v,
        vendor_resolved_by="gstin",
        gstin_in_master=True,
        gstin_vendor_id=v.id,
        referenced_po_found=True,
        referenced_po_vendor_id=p.vendor_id,
        purchase_orders=[p],
        grns=grns if grns is not None else [grn_for(p)],
    )
    base.update(kw)
    return ErpContext(**base)  # type: ignore[arg-type]


def prior(number: str, total: str, when: date, vendor_id: str = "v1") -> PriorInvoice:
    return PriorInvoice(
        source="ledger",
        reference="L-1",
        vendor_id=vendor_id,
        invoice_number=number,
        invoice_date=when,
        grand_total=D(total),
    )
