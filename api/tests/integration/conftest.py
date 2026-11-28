"""Integration fixtures: a fresh Postgres database per test session, cleaned between tests."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
GOLDEN = REPO / "data" / "golden"


def _admin_url() -> str:
    return os.environ["TEST_ADMIN_DATABASE_URL"]


def _test_db_name() -> str:
    return os.environ["DATABASE_URL"].rsplit("/", 1)[1]


@pytest.fixture(scope="session")
def database() -> Iterator[None]:
    try:
        conn = psycopg.connect(_admin_url(), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable (start it with `docker compose up -d db`)")
    name = _test_db_name()
    with conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    from app.seed import ensure_users_and_agent, load_erp, migrate

    migrate(os.environ["DATABASE_URL"])
    load_erp(json.loads((GOLDEN / "erp_seed.json").read_text(encoding="utf-8")))
    ensure_users_and_agent("test-password", "L1")
    yield


@pytest.fixture
def clean_db(database: None) -> Iterator[None]:
    """Remove everything cases created (audit rows stay: they are append-only by design)."""
    from app.db.session import session_scope

    def wipe() -> None:
        with session_scope() as s:
            s.execute(
                text("""
                DELETE FROM erp.payment_status WHERE idempotency_key IN
                    (SELECT idempotency_key FROM erp.ap_ledger_entries WHERE case_id IS NOT NULL);
                DELETE FROM erp.ap_ledger_entries WHERE case_id IS NOT NULL;
                DELETE FROM ap.llm_calls; DELETE FROM ap.agent_memory;
                DELETE FROM ap.invoice_line_allocations; DELETE FROM ap.human_actions;
                DELETE FROM ap.writeups; DELETE FROM ap.exceptions; DELETE FROM ap.match_results;
                DELETE FROM ap.extracted_invoices; DELETE FROM ap.cases; DELETE FROM ap.invoice_files;
                UPDATE ap.agent_profile SET autonomy_level = 'L1';
            """)
            )

    wipe()
    yield
    wipe()


def golden_pdf(stem_prefix: str) -> tuple[bytes, dict]:  # type: ignore[type-arg]
    pdf = next((GOLDEN / "invoices").glob(f"{stem_prefix}*.pdf"))
    truth = json.loads((pdf.parent / f"{pdf.stem}.truth.json").read_text())
    return pdf.read_bytes(), truth
