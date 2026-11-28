"""SQLAlchemy models for the ``erp`` (mock ERP), ``ap`` (this app) and ``audit`` schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

MONEY = Numeric(16, 2)
QTY = Numeric(14, 3)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


# ============================================================================ erp


class ErpVendor(Base):
    __tablename__ = "vendors"
    __table_args__ = {"schema": "erp"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    state_code: Mapped[str] = mapped_column(String(2))
    pan: Mapped[str] = mapped_column(String(10))
    bank_account_number: Mapped[str] = mapped_column(String(18))
    bank_ifsc: Mapped[str] = mapped_column(String(11))
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ErpPurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = {"schema": "erp"}

    po_number: Mapped[str] = mapped_column(String(40), primary_key=True)
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("erp.vendors.id"), index=True)
    po_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    buyer_gstin: Mapped[str] = mapped_column(String(15))
    ship_to_state_code: Mapped[str] = mapped_column(String(2))
    status: Mapped[str] = mapped_column(String(20))
    lines: Mapped[list[ErpPoLine]] = relationship(order_by="ErpPoLine.line_no", lazy="selectin")


class ErpPoLine(Base):
    __tablename__ = "po_lines"
    __table_args__ = (UniqueConstraint("po_number", "line_no"), {"schema": "erp"})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_number: Mapped[str] = mapped_column(ForeignKey("erp.purchase_orders.po_number"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(200))
    hsn_code: Mapped[str] = mapped_column(String(8))
    uom: Mapped[str] = mapped_column(String(3))
    qty_ordered: Mapped[Decimal] = mapped_column(QTY)
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))


class ErpGrn(Base):
    __tablename__ = "grns"
    __table_args__ = {"schema": "erp"}

    grn_number: Mapped[str] = mapped_column(String(40), primary_key=True)
    po_number: Mapped[str] = mapped_column(ForeignKey("erp.purchase_orders.po_number"), index=True)
    received_date: Mapped[date] = mapped_column(Date)
    warehouse: Mapped[str] = mapped_column(String(40))
    lines: Mapped[list[ErpGrnLine]] = relationship(order_by="ErpGrnLine.po_line_no", lazy="selectin")


class ErpGrnLine(Base):
    __tablename__ = "grn_lines"
    __table_args__ = {"schema": "erp"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grn_number: Mapped[str] = mapped_column(ForeignKey("erp.grns.grn_number"))
    po_line_no: Mapped[int] = mapped_column(Integer)
    item_code: Mapped[str] = mapped_column(String(20))
    qty_received: Mapped[Decimal] = mapped_column(QTY)
    qty_accepted: Mapped[Decimal] = mapped_column(QTY)
    qty_rejected: Mapped[Decimal] = mapped_column(QTY)
    rejection_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ErpLedgerEntry(Base):
    """Postings made by the Executor (only ``app.agents.executor`` writes here)."""

    __tablename__ = "ap_ledger_entries"
    __table_args__ = {"schema": "erp"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("erp.vendors.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(60))
    invoice_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    posted_by: Mapped[str] = mapped_column(String(120))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    allocations: Mapped[list[Any]] = mapped_column(JSONB, default=list)


class ErpPaymentStatus(Base):
    __tablename__ = "payment_status"
    __table_args__ = {"schema": "erp"}

    idempotency_key: Mapped[str] = mapped_column(
        ForeignKey("erp.ap_ledger_entries.idempotency_key"), primary_key=True)
    status: Mapped[str] = mapped_column(String(10))  # held | released
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


# ============================================================================ ap


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": "ap"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(200))


class AgentProfile(Base):
    __tablename__ = "agent_profile"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    agent_id: Mapped[str] = mapped_column(String(80), default="agent:three-way-match")
    name: Mapped[str] = mapped_column(String(80), default="Matcha")
    description: Mapped[str] = mapped_column(Text)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.users.id"))
    autonomy_level: Mapped[str] = mapped_column(String(2), default="L1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class InvoiceFile(Base):
    __tablename__ = "invoice_files"
    __table_args__ = {"schema": "ap"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = {"schema": "ap"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    invoice_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.invoice_files.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), index=True, default="received")
    autonomy_level_at_run: Mapped[str] = mapped_column(String(2))
    policy_version_hash: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str | None] = mapped_column(String(30), nullable=True)
    decision_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    execution_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    grand_total: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    invoice_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    max_severity: Mapped[str | None] = mapped_column(String(10), nullable=True)
    waiting_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    duplicate_file: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExtractedInvoiceRow(Base):
    __tablename__ = "extracted_invoices"
    __table_args__ = {"schema": "ap"}

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    boxes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class MatchResultRow(Base):
    __tablename__ = "match_results"
    __table_args__ = {"schema": "ap"}

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ExceptionRow(Base):
    __tablename__ = "exceptions"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), index=True)
    code: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str] = mapped_column(String(10))
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class InvoiceLineAllocation(Base):
    __tablename__ = "invoice_line_allocations"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), index=True)
    invoice_line_no: Mapped[int] = mapped_column(Integer)
    po_number: Mapped[str] = mapped_column(String(40))
    po_line_no: Mapped[int] = mapped_column(Integer)
    grn_number: Mapped[str] = mapped_column(String(40))
    qty: Mapped[Decimal] = mapped_column(QTY)


class WriteupRow(Base):
    __tablename__ = "writeups"
    __table_args__ = {"schema": "ap"}

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), primary_key=True)
    summary: Mapped[str] = mapped_column(Text)
    email_draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanations: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    generated_by: Mapped[str] = mapped_column(String(20))
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class HumanActionRow(Base):
    __tablename__ = "human_actions"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.cases.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ap.users.id"))
    action: Mapped[str] = mapped_column(String(10))
    comment: Mapped[str] = mapped_column(Text, default="")
    edits: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentMemory(Base):
    __tablename__ = "agent_memory"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(10))
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_from_case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(200))
    owner: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), index=True, default="proposed")
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LlmCall(Base):
    """Token/latency accounting. Prompt bodies are never stored."""

    __tablename__ = "llm_calls"
    __table_args__ = {"schema": "ap"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    agent: Mapped[str] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    prompt_name: Mapped[str] = mapped_column(String(60))
    prompt_version: Mapped[str] = mapped_column(String(20))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_estimate: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ============================================================================ audit


class AuditEvent(Base):
    """Append-only, hash-chained. A trigger rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "audit_event"
    __table_args__ = {"schema": "audit"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(200), index=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
