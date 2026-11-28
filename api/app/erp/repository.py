"""ERP access interface. The mock ERP lives in Postgres; a real connector would implement this."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from app.schemas.models import Allocation, ErpContext, ExtractedInvoice, Vendor


@dataclass(frozen=True)
class LedgerPosting:
    """One AP ledger posting made by the Executor."""

    idempotency_key: str
    case_id: str | None
    vendor_id: str
    invoice_number: str
    invoice_date: date
    amount: Decimal
    posted_by: str
    allocations: tuple[Allocation, ...]
    due_date: date


@dataclass(frozen=True)
class PostingOutcome:
    ledger_entry_id: str
    created: bool  # False when the idempotency key already existed


class ErpRepository(Protocol):
    """Read side used by Intake/Matcher; write side used only by the Executor."""

    def context_for(
        self, invoice: ExtractedInvoice, exclude_case_id: str | None = None
    ) -> ErpContext:
        """Vendor, candidate POs, GRNs, already-invoiced quantities and prior invoices."""
        ...

    def get_vendor(self, vendor_id: str) -> Vendor | None: ...

    def post_invoice(self, posting: LedgerPosting) -> PostingOutcome:
        """Insert a ledger entry; idempotent on ``posting.idempotency_key``."""
        ...

    def set_payment_status(
        self, idempotency_key: str, status: str, due_date: date | None
    ) -> None: ...


def idempotency_key(vendor_id: str, invoice_number: str, invoice_date: date) -> str:
    """SPEC §4.5: vendor_id + invoice_number + invoice_date."""
    return f"{vendor_id}|{invoice_number}|{invoice_date.isoformat()}"
