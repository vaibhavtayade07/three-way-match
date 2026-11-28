"""Migrate the database and load the mock ERP + demo users (``make seed``). Idempotent."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.audit.log import append_event
from app.auth import hash_password
from app.config import get_settings
from app.db.models import (
    AgentProfile,
    ErpGrn,
    ErpGrnLine,
    ErpLedgerEntry,
    ErpPaymentStatus,
    ErpPoLine,
    ErpPurchaseOrder,
    ErpVendor,
    User,
)
from app.db.session import session_scope

API_DIR = Path(__file__).resolve().parents[1]
DEMO_USERS = [
    ("clerk@demo.local", "Asha Clerk", "ap_clerk"),
    ("owner@demo.local", "Rohan Owner", "ap_owner"),
    ("auditor@demo.local", "Meera Auditor", "auditor"),
]


def migrate(url: str | None = None) -> None:
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    if url:
        cfg.attributes["url"] = url
    command.upgrade(cfg, "head")


def load_erp(seed: dict[str, Any]) -> bool:
    with session_scope() as s:
        if s.execute(select(func.count()).select_from(ErpVendor)).scalar_one() > 0:
            return False
        for v in seed["vendors"]:
            s.add(ErpVendor(**{**v, "id": uuid.UUID(v["id"])}))
        s.flush()
        for p in seed["purchase_orders"]:
            s.add(
                ErpPurchaseOrder(
                    po_number=p["po_number"],
                    vendor_id=uuid.UUID(p["vendor_id"]),
                    po_date=date.fromisoformat(p["po_date"]),
                    currency=p["currency"],
                    buyer_gstin=p["buyer_gstin"],
                    ship_to_state_code=p["ship_to_state_code"],
                    status=p["status"],
                )
            )
            for ln in p["lines"]:
                s.add(
                    ErpPoLine(
                        po_number=p["po_number"],
                        line_no=ln["line_no"],
                        item_code=ln["item_code"],
                        description=ln["description"],
                        hsn_code=ln["hsn_code"],
                        uom=ln["uom"],
                        qty_ordered=Decimal(ln["qty_ordered"]),
                        unit_price=Decimal(ln["unit_price"]),
                        gst_rate=Decimal(ln["gst_rate"]),
                    )
                )
        s.flush()
        for g in seed["grns"]:
            s.add(
                ErpGrn(
                    grn_number=g["grn_number"],
                    po_number=g["po_number"],
                    received_date=date.fromisoformat(g["received_date"]),
                    warehouse=g["warehouse"],
                )
            )
            for gl in g["lines"]:
                s.add(
                    ErpGrnLine(
                        grn_number=g["grn_number"],
                        po_line_no=gl["po_line_no"],
                        item_code=gl["item_code"],
                        qty_received=Decimal(gl["qty_received"]),
                        qty_accepted=Decimal(gl["qty_accepted"]),
                        qty_rejected=Decimal(gl["qty_rejected"]),
                        rejection_reason=gl["rejection_reason"],
                    )
                )
        s.flush()
        for h in seed.get("ledger_history", []):
            s.add(
                ErpLedgerEntry(
                    id=uuid.UUID(h["id"]),
                    idempotency_key=h["idempotency_key"],
                    case_id=None,
                    vendor_id=uuid.UUID(h["vendor_id"]),
                    invoice_number=h["invoice_number"],
                    invoice_date=date.fromisoformat(h["invoice_date"]),
                    amount=Decimal(h["amount"]),
                    posted_by=h["posted_by"],
                    allocations=h["allocations"],
                )
            )
            s.flush()
            s.add(ErpPaymentStatus(idempotency_key=h["idempotency_key"], status="released"))
        append_event(
            s,
            "system.erp_seeded",
            "system",
            None,
            {
                "vendors": len(seed["vendors"]),
                "purchase_orders": len(seed["purchase_orders"]),
                "grns": len(seed["grns"]),
                "ledger_history": len(seed.get("ledger_history", [])),
            },
        )
    return True


def ensure_users_and_agent(password: str, level: str) -> None:
    with session_scope() as s:
        for email, name, role in DEMO_USERS:
            user = s.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is None:
                s.add(
                    User(
                        email=email,
                        display_name=name,
                        role=role,
                        password_hash=hash_password(password),
                    )
                )
        s.flush()
        owner = s.execute(select(User).where(User.email == "owner@demo.local")).scalar_one()
        if s.get(AgentProfile, 1) is None:
            s.add(
                AgentProfile(
                    id=1,
                    agent_id="agent:three-way-match",
                    name="Matcha",
                    owner_user_id=owner.id,
                    autonomy_level=level,
                    description="Performs accounts-payable three-way matching (PO, GRN, supplier "
                    "invoice), applies AP policy and prepares postings for approval.",
                )
            )
            append_event(
                s,
                "agent.created",
                "system",
                None,
                {
                    "agent_id": "agent:three-way-match",
                    "owner": owner.email,
                    "autonomy_level": level,
                },
            )


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed-file", type=Path, default=Path(settings.golden_dir) / "erp_seed.json"
    )
    parser.add_argument("--skip-migrate", action="store_true")
    args = parser.parse_args(argv)
    if not args.skip_migrate:
        migrate()
    loaded = load_erp(json.loads(args.seed_file.read_text(encoding="utf-8")))
    ensure_users_and_agent(settings.demo_password, settings.default_autonomy_level)
    print("ERP loaded" if loaded else "ERP already present; users/agent ensured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
