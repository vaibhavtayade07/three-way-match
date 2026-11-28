"""In-memory ERP built from ``data/golden/erp_seed.json``. Used by the eval and unit tests."""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.erp.repository import LedgerPosting, PostingOutcome
from app.schemas.models import (
    ErpContext,
    ExtractedInvoice,
    Grn,
    PriorInvoice,
    PurchaseOrder,
    Vendor,
)


@dataclass
class _Entry:
    id: str
    vendor_id: str
    invoice_number: str
    invoice_date: date
    amount: Decimal
    idempotency_key: str
    case_id: str | None
    allocations: list[dict[str, str]]
    payment_status: str | None = None
    due_date: date | None = None


@dataclass
class InMemoryErpRepository:
    vendors: dict[str, Vendor]
    purchase_orders: dict[str, PurchaseOrder]
    grns: list[Grn]
    ledger: dict[str, _Entry] = field(default_factory=dict)
    in_flight: list[PriorInvoice] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_seed(cls, path: Path) -> InMemoryErpRepository:
        seed: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        repo = cls(
            vendors={v["id"]: Vendor.model_validate(v) for v in seed["vendors"]},
            purchase_orders={
                p["po_number"]: PurchaseOrder.model_validate(p) for p in seed["purchase_orders"]
            },
            grns=[Grn.model_validate(g) for g in seed["grns"]],
        )
        for h in seed.get("ledger_history", []):
            repo.ledger[h["idempotency_key"]] = _Entry(
                id=h["id"],
                vendor_id=h["vendor_id"],
                invoice_number=h["invoice_number"],
                invoice_date=date.fromisoformat(h["invoice_date"]),
                amount=Decimal(h["amount"]),
                idempotency_key=h["idempotency_key"],
                case_id=h.get("case_id"),
                allocations=h.get("allocations", []),
                payment_status="released",
            )
        return repo

    # ------------------------------------------------------------------ read
    def get_vendor(self, vendor_id: str) -> Vendor | None:
        return self.vendors.get(vendor_id)

    def context_for(
        self, invoice: ExtractedInvoice, exclude_case_id: str | None = None
    ) -> ErpContext:
        gstin_vendor = next(
            (v for v in self.vendors.values() if v.gstin == invoice.supplier_gstin), None
        )
        ref_po = self.purchase_orders.get(invoice.po_reference or "")
        vendor = gstin_vendor
        resolved_by = "gstin" if gstin_vendor else "none"
        if vendor is None and ref_po is not None:
            vendor = self.vendors.get(ref_po.vendor_id)
            resolved_by = "po_reference"
        pos: list[PurchaseOrder] = []
        if ref_po is not None:
            pos.append(ref_po)
        if vendor is not None:
            pos.extend(
                po
                for po in self.purchase_orders.values()
                if po.vendor_id == vendor.id
                and po.status != "closed"
                and po.po_number != (ref_po.po_number if ref_po else None)
            )
        po_numbers = {po.po_number for po in pos}
        already: dict[str, Decimal] = {}
        priors: list[PriorInvoice] = []
        for e in self.ledger.values():
            for a in e.allocations:
                if a["po_number"] in po_numbers:
                    key = f"{a['po_number']}#{a['po_line_no']}"
                    already[key] = already.get(key, Decimal("0")) + Decimal(str(a["qty"]))
            if (
                vendor is not None
                and e.vendor_id == vendor.id
                and (exclude_case_id is None or e.case_id != exclude_case_id)
            ):
                priors.append(
                    PriorInvoice(
                        source="ledger",
                        reference=e.id,
                        vendor_id=e.vendor_id,
                        invoice_number=e.invoice_number,
                        invoice_date=e.invoice_date,
                        grand_total=e.amount,
                    )
                )
        priors.extend(
            p
            for p in self.in_flight
            if vendor is not None and p.vendor_id == vendor.id and p.reference != exclude_case_id
        )
        return ErpContext(
            vendor=vendor,
            vendor_resolved_by=resolved_by,
            gstin_in_master=gstin_vendor is not None,
            gstin_vendor_id=gstin_vendor.id if gstin_vendor else None,
            referenced_po_found=ref_po is not None,
            referenced_po_vendor_id=ref_po.vendor_id if ref_po else None,
            purchase_orders=pos,
            grns=[g for g in self.grns if g.po_number in po_numbers],
            already_invoiced=already,
            prior_invoices=priors,
        )

    # ------------------------------------------------------------------ write (Executor only)
    def post_invoice(self, posting: LedgerPosting) -> PostingOutcome:
        with self._lock:
            existing = self.ledger.get(posting.idempotency_key)
            if existing is not None:
                return PostingOutcome(ledger_entry_id=existing.id, created=False)
            entry = _Entry(
                id=str(uuid.uuid4()),
                vendor_id=posting.vendor_id,
                invoice_number=posting.invoice_number,
                invoice_date=posting.invoice_date,
                amount=posting.amount,
                idempotency_key=posting.idempotency_key,
                case_id=posting.case_id,
                allocations=[
                    {"po_number": a.po_number, "po_line_no": str(a.po_line_no), "qty": str(a.qty)}
                    for a in posting.allocations
                ],
                due_date=posting.due_date,
            )
            self.ledger[posting.idempotency_key] = entry
            return PostingOutcome(ledger_entry_id=entry.id, created=True)

    def set_payment_status(self, idempotency_key: str, status: str, due_date: date | None) -> None:
        with self._lock:
            entry = self.ledger[idempotency_key]
            entry.payment_status = status
            entry.due_date = due_date
