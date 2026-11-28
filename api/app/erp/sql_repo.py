"""Postgres-backed mock ERP implementing ``ErpRepository``."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import (
    Case,
    ErpGrn,
    ErpLedgerEntry,
    ErpPaymentStatus,
    ErpPurchaseOrder,
    ErpVendor,
)
from app.db.session import session_scope
from app.erp.repository import LedgerPosting, PostingOutcome
from app.schemas.models import (
    ErpContext,
    ExtractedInvoice,
    Grn,
    GrnLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Vendor,
)

NOT_PRIOR = ("rejected", "failed", "observed")


def _vendor(v: ErpVendor) -> Vendor:
    return Vendor(
        id=str(v.id),
        code=v.code,
        legal_name=v.legal_name,
        gstin=v.gstin,
        state_code=v.state_code,
        pan=v.pan,
        bank_account_number=v.bank_account_number,
        bank_ifsc=v.bank_ifsc,
        payment_terms_days=v.payment_terms_days,
        is_active=v.is_active,
    )


def _po(p: ErpPurchaseOrder) -> PurchaseOrder:
    return PurchaseOrder(
        po_number=p.po_number,
        vendor_id=str(p.vendor_id),
        po_date=p.po_date,
        currency=p.currency,
        buyer_gstin=p.buyer_gstin,
        ship_to_state_code=p.ship_to_state_code,
        status=p.status,
        lines=[
            PoLine(
                line_no=ln.line_no,
                item_code=ln.item_code,
                description=ln.description,
                hsn_code=ln.hsn_code,
                uom=ln.uom,
                qty_ordered=ln.qty_ordered,
                unit_price=ln.unit_price,
                gst_rate=ln.gst_rate,
            )
            for ln in p.lines
        ],
    )


def _grn(g: ErpGrn) -> Grn:
    return Grn(
        grn_number=g.grn_number,
        po_number=g.po_number,
        received_date=g.received_date,
        warehouse=g.warehouse,
        lines=[
            GrnLine(
                po_line_no=gl.po_line_no,
                item_code=gl.item_code,
                qty_received=gl.qty_received,
                qty_accepted=gl.qty_accepted,
                qty_rejected=gl.qty_rejected,
                rejection_reason=gl.rejection_reason,
            )
            for gl in g.lines
        ],
    )


class SqlErpRepository:
    def get_vendor(self, vendor_id: str) -> Vendor | None:
        with session_scope() as s:
            v = s.get(ErpVendor, uuid.UUID(vendor_id))
            return _vendor(v) if v else None

    def get_vendor_by_gstin(self, gstin: str) -> Vendor | None:
        with session_scope() as s:
            v = s.execute(select(ErpVendor).where(ErpVendor.gstin == gstin)).scalar_one_or_none()
            return _vendor(v) if v else None

    def context_for(
        self, invoice: ExtractedInvoice, exclude_case_id: str | None = None
    ) -> ErpContext:
        with session_scope() as s:
            gv = s.execute(
                select(ErpVendor).where(
                    ErpVendor.gstin == invoice.supplier_gstin, ErpVendor.is_active.is_(True)
                )
            ).scalar_one_or_none()
            ref = s.get(ErpPurchaseOrder, invoice.po_reference) if invoice.po_reference else None
            vendor = gv
            resolved = "gstin" if gv else "none"
            if vendor is None and ref is not None:
                vendor = s.get(ErpVendor, ref.vendor_id)
                resolved = "po_reference"
            pos: list[ErpPurchaseOrder] = [ref] if ref is not None else []
            if vendor is not None:
                pos += list(
                    s.execute(
                        select(ErpPurchaseOrder).where(
                            ErpPurchaseOrder.vendor_id == vendor.id,
                            ErpPurchaseOrder.status != "closed",
                            ErpPurchaseOrder.po_number != (ref.po_number if ref else ""),
                        )
                    ).scalars()
                )
            po_numbers = {p.po_number for p in pos}
            grns = (
                list(s.execute(select(ErpGrn).where(ErpGrn.po_number.in_(po_numbers))).scalars())
                if po_numbers
                else []
            )

            already: dict[str, Decimal] = {}
            priors: list[PriorInvoice] = []
            if vendor is not None or po_numbers:
                entries = s.execute(select(ErpLedgerEntry)).scalars().all() if po_numbers else []
                for e in entries:
                    for a in e.allocations or []:
                        if a["po_number"] in po_numbers:
                            key = f"{a['po_number']}#{a['po_line_no']}"
                            already[key] = already.get(key, Decimal("0")) + Decimal(str(a["qty"]))
            if vendor is not None:
                excl = uuid.UUID(exclude_case_id) if exclude_case_id else None
                for e in s.execute(
                    select(ErpLedgerEntry).where(ErpLedgerEntry.vendor_id == vendor.id)
                ).scalars():
                    if excl is not None and e.case_id == excl:
                        continue
                    priors.append(
                        PriorInvoice(
                            source="ledger",
                            reference=str(e.id),
                            vendor_id=str(e.vendor_id),
                            invoice_number=e.invoice_number,
                            invoice_date=e.invoice_date,
                            grand_total=e.amount,
                        )
                    )
                q = select(Case).where(
                    Case.vendor_id == vendor.id,
                    Case.status.notin_(NOT_PRIOR),
                    Case.invoice_number.is_not(None),
                    Case.status != "posted",
                )
                if excl is not None:
                    q = q.where(Case.id != excl)
                for c in s.execute(q).scalars():
                    if c.invoice_date is None or c.grand_total is None or c.invoice_number is None:
                        continue
                    priors.append(
                        PriorInvoice(
                            source="case",
                            reference=str(c.id),
                            vendor_id=str(c.vendor_id),
                            invoice_number=c.invoice_number,
                            invoice_date=c.invoice_date,
                            grand_total=c.grand_total,
                        )
                    )
            return ErpContext(
                vendor=_vendor(vendor) if vendor else None,
                vendor_resolved_by=resolved,
                gstin_in_master=gv is not None,
                gstin_vendor_id=str(gv.id) if gv else None,
                referenced_po_found=ref is not None,
                referenced_po_vendor_id=str(ref.vendor_id) if ref else None,
                purchase_orders=[_po(p) for p in pos],
                grns=[_grn(g) for g in grns],
                already_invoiced=already,
                prior_invoices=priors,
            )

    # ------------------------------------------------------------------ Executor-only writes
    def post_invoice(self, posting: LedgerPosting) -> PostingOutcome:
        with session_scope() as s:
            stmt = (
                insert(ErpLedgerEntry)
                .values(
                    id=uuid.uuid4(),
                    idempotency_key=posting.idempotency_key,
                    case_id=uuid.UUID(posting.case_id) if posting.case_id else None,
                    vendor_id=uuid.UUID(posting.vendor_id),
                    invoice_number=posting.invoice_number,
                    invoice_date=posting.invoice_date,
                    amount=posting.amount,
                    posted_by=posting.posted_by,
                    allocations=[
                        {
                            "po_number": a.po_number,
                            "po_line_no": a.po_line_no,
                            "grn_number": a.grn_number,
                            "qty": str(a.qty),
                        }
                        for a in posting.allocations
                    ],
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(ErpLedgerEntry.id)
            )
            new_id = s.execute(stmt).scalar_one_or_none()
            if new_id is not None:
                return PostingOutcome(ledger_entry_id=str(new_id), created=True)
            existing = s.execute(
                select(ErpLedgerEntry.id).where(
                    ErpLedgerEntry.idempotency_key == posting.idempotency_key
                )
            ).scalar_one()
            return PostingOutcome(ledger_entry_id=str(existing), created=False)

    def set_payment_status(self, idempotency_key: str, status: str, due_date: date | None) -> None:
        with session_scope() as s:
            stmt = (
                insert(ErpPaymentStatus)
                .values(
                    idempotency_key=idempotency_key,
                    status=status,
                    due_date=due_date,
                )
                .on_conflict_do_update(
                    index_elements=["idempotency_key"],
                    set_={"status": status, "due_date": due_date},
                )
            )
            s.execute(stmt)
