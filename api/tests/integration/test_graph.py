"""Full graph in mock mode against Postgres (M3 acceptance)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.agents.runtime import make_runner
from app.audit.log import verify_chain
from app.config import get_settings
from app.db.models import AuditEvent, Case, ErpLedgerEntry
from app.db.session import session_scope
from app.schemas.models import HumanAction
from app.services.uploads import register_upload
from tests.integration.conftest import GOLDEN, golden_pdf

pytestmark = pytest.mark.db

SCENARIOS = [m for m in json.loads((GOLDEN / "manifest.json").read_text())]
ONE_PER_SCENARIO = list({m["scenario"]: m for m in SCENARIOS}.values())


def set_level(level: str) -> None:
    with session_scope() as s:
        s.execute(text("UPDATE ap.agent_profile SET autonomy_level = :l"), {"l": level})


def run_case(runner: Any, pdf: bytes, level: str = "L1", name: str = "x.pdf") -> str:
    set_level(level)
    new = register_upload(pdf, name, "application/pdf", "clerk@demo.local", get_settings())
    runner.start(new.case_id, new.invoice_file_id, new.autonomy_level, new.policy_hash)
    return new.case_id


def case_row(case_id: str) -> Case:
    with session_scope() as s:
        row = s.get(Case, case_id)
        assert row is not None
        return row


@pytest.fixture
def runner(clean_db: None) -> Any:
    r, pool = make_runner()
    yield r
    pool.close()


@pytest.mark.parametrize("item", ONE_PER_SCENARIO, ids=lambda m: m["scenario"])
def test_each_scenario_runs_end_to_end_at_l2(runner: Any, item: dict[str, Any]) -> None:
    pdf = (GOLDEN / "invoices" / item["file"]).read_bytes()
    truth = json.loads(
        (GOLDEN / "invoices" / item["file"].replace(".pdf", ".truth.json")).read_text()
    )
    case_id = run_case(runner, pdf, "L2")
    row = case_row(case_id)
    expected = truth["expected_decision"]["L2"]
    assert row.decision == expected["outcome"]
    if expected["auto_execute"]:
        assert row.status == "posted"
    else:
        assert row.status == "awaiting_approval"
        assert runner.is_waiting_for_human(case_id)
    with session_scope() as s:
        codes = {
            r[0]
            for r in s.execute(
                text("SELECT code FROM ap.exceptions WHERE case_id = :c"), {"c": case_id}
            )
        }
    assert codes == set(truth["expected_exceptions"])


def test_l0_observes_and_never_posts(runner: Any) -> None:
    pdf, _ = golden_pdf("001_")
    case_id = run_case(runner, pdf, "L0")
    assert case_row(case_id).status == "observed"
    with session_scope() as s:
        assert (
            s.execute(
                select(func.count())
                .select_from(ErpLedgerEntry)
                .where(ErpLedgerEntry.case_id.is_not(None))
            ).scalar_one()
            == 0
        )


def test_approve_resumes_and_posts_once(runner: Any) -> None:
    pdf, _ = golden_pdf("001_")
    case_id = run_case(runner, pdf, "L1")
    assert case_row(case_id).status == "awaiting_approval"
    runner.resume(
        case_id,
        HumanAction(
            action="approve", user_email="owner@demo.local", user_role="ap_owner", comment="ok"
        ),
    )
    row = case_row(case_id)
    assert row.status == "posted", row.error
    assert row.execution_json["posted"] is True


def test_reject_closes_case(runner: Any) -> None:
    pdf, _ = golden_pdf("044_")
    case_id = run_case(runner, pdf, "L2")
    runner.resume(
        case_id,
        HumanAction(
            action="reject",
            user_email="clerk@demo.local",
            user_role="ap_clerk",
            comment="price too high",
        ),
    )
    assert case_row(case_id).status == "rejected"


def test_interrupt_survives_restart(runner: Any) -> None:
    """A case waiting for approval resumes on a brand-new runner/checkpointer connection."""
    pdf, _ = golden_pdf("002_")
    case_id = run_case(runner, pdf, "L1")
    assert case_row(case_id).status == "awaiting_approval"
    fresh, pool = make_runner()  # simulates an API restart: new graph, new pool
    try:
        assert fresh.is_waiting_for_human(case_id)
        fresh.resume(
            case_id,
            HumanAction(action="approve", user_email="owner@demo.local", user_role="ap_owner"),
        )
    finally:
        pool.close()
    assert case_row(case_id).status == "posted"


def test_executor_blocks_clerk_on_critical_even_if_graph_is_resumed(runner: Any) -> None:
    pdf, _ = golden_pdf("085_")  # bank detail change → critical
    case_id = run_case(runner, pdf, "L3")
    runner.resume(
        case_id, HumanAction(action="approve", user_email="clerk@demo.local", user_role="ap_clerk")
    )
    row = case_row(case_id)
    assert row.status == "failed"
    assert "owner" in (row.error or "")


def test_duplicate_posting_impossible(runner: Any) -> None:
    pdf, _ = golden_pdf("001_")
    first = run_case(runner, pdf, "L2")
    assert case_row(first).status == "posted"
    # Same document again: flagged as duplicate (critical) and never auto-posted.
    second = run_case(runner, pdf, "L3")
    row = case_row(second)
    assert row.duplicate_file is True
    assert row.status == "awaiting_approval"
    with session_scope() as s:
        codes = {
            r[0]
            for r in s.execute(
                text("SELECT code FROM ap.exceptions WHERE case_id = :c"), {"c": second}
            )
        }
    assert "DUPLICATE_INVOICE" in codes
    # Even if the owner approves, the idempotency key prevents a second ledger entry.
    runner.resume(
        second, HumanAction(action="approve", user_email="owner@demo.local", user_role="ap_owner")
    )
    assert case_row(second).execution_json["already_posted"] is True
    with session_scope() as s:
        assert (
            s.execute(
                select(func.count())
                .select_from(ErpLedgerEntry)
                .where(ErpLedgerEntry.case_id.is_not(None))
            ).scalar_one()
            == 1
        )


def test_audit_chain_verifies_and_is_append_only(runner: Any) -> None:
    pdf, _ = golden_pdf("003_")
    run_case(runner, pdf, "L2")
    with session_scope() as s:
        assert verify_chain(s)["ok"] is True
        types = {r[0] for r in s.execute(select(AuditEvent.event_type))}
    assert {"agent.step.started", "agent.step.completed", "invoice.uploaded"} <= types
    for stmt in (
        "UPDATE audit.audit_event SET actor = 'x'",
        "DELETE FROM audit.audit_event",
        "TRUNCATE audit.audit_event",
    ):
        with pytest.raises(DBAPIError, match="append-only"), session_scope() as s:
            s.execute(text(stmt))


def test_tampering_is_detected_by_verify(database: None) -> None:
    """Simulate a superuser bypassing the trigger; verify must report the break."""
    with session_scope() as s:
        s.execute(
            text("ALTER TABLE audit.audit_event DISABLE TRIGGER audit_event_no_update_delete")
        )
        last = s.execute(select(func.max(AuditEvent.id))).scalar_one()
        s.execute(text("UPDATE audit.audit_event SET actor = 'mallory' WHERE id = :i"), {"i": last})
        result = verify_chain(s)
        s.rollback()
    assert result["ok"] is False
    assert result["first_break"]["id"] == last
