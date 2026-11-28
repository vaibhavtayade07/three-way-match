"""API tests (M5 + M7 acceptance). The graph runs inline so responses are deterministic."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import GOLDEN, REPO, golden_pdf

pytestmark = pytest.mark.db
os.environ["RUN_GRAPH_INLINE"] = "true"


@pytest.fixture
def app(clean_db: None) -> Iterator[Any]:
    from app.config import get_settings

    get_settings.cache_clear()
    from app.api.limits import limiter
    from app.main import create_app

    limiter.reset()
    application = create_app()
    with TestClient(application) as client:
        yield client


def login(client: TestClient, who: str) -> TestClient:
    r = client.post(
        "/api/auth/login", json={"email": f"{who}@demo.local", "password": "test-password"}
    )
    assert r.status_code == 200, r.text
    return client


def set_level(client: TestClient, level: str) -> None:
    login(client, "owner")
    r = client.put("/api/agent/autonomy", json={"level": level, "reason": "test setup"})
    assert r.status_code == 200, r.text


def upload(client: TestClient, pdf: bytes, name: str = "inv.pdf") -> str:
    r = client.post("/api/invoices", files={"file": (name, pdf, "application/pdf")})
    assert r.status_code == 202, r.text
    return str(r.json()["case_id"])


# ------------------------------------------------------------------ basics


def test_health_and_openapi(app: TestClient) -> None:
    r = app.get("/api/health")
    assert r.status_code == 200 and r.json()["database"]["ok"] is True
    assert r.json()["llm"]["provider"] == "mock"
    assert app.get("/api/openapi.json").status_code == 200
    assert app.get("/api/docs").status_code == 200


def test_auth_flow_and_problem_json(app: TestClient) -> None:
    r = app.get("/api/me")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["title"] == "Unauthorized" and r.json()["request_id"]
    bad = app.post("/api/auth/login", json={"email": "owner@demo.local", "password": "nope"})
    assert bad.status_code == 401
    login(app, "clerk")
    me = app.get("/api/me").json()
    assert me["user"]["role"] == "ap_clerk"
    cookie = app.cookies.get("twm_session")
    assert cookie
    app.post("/api/auth/logout")
    assert app.get("/api/me").status_code == 401


def test_login_is_rate_limited(app: TestClient) -> None:
    codes = [
        app.post("/api/auth/login", json={"email": "x@demo.local", "password": "x"}).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_session_cookie_is_httponly_and_lax(app: TestClient) -> None:
    r = app.post("/api/auth/login", json={"email": "owner@demo.local", "password": "test-password"})
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header


def test_autonomy_dial_roles_and_l4(app: TestClient) -> None:
    login(app, "clerk")
    assert (
        app.put("/api/agent/autonomy", json={"level": "L2", "reason": "please"}).status_code == 403
    )
    login(app, "owner")
    r = app.put("/api/agent/autonomy", json={"level": "L4", "reason": "go wild"})
    assert r.status_code == 400 and "90 days" in r.json()["detail"]
    assert app.put("/api/agent/autonomy", json={"level": "L2", "reason": "x"}).status_code == 422
    r = app.put("/api/agent/autonomy", json={"level": "L3", "reason": "pilot week 2"})
    assert r.json()["autonomy_level"] == "L3"
    hist = app.get("/api/agent/autonomy/history").json()["items"]
    assert hist[0]["to"] == "L3" and hist[0]["reason"] == "pilot week 2"


def test_upload_rejects_non_pdf(app: TestClient) -> None:
    login(app, "clerk")
    r = app.post("/api/invoices", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 415
    login(app, "auditor")
    pdf, _ = golden_pdf("001_")
    r = app.post("/api/invoices", files={"file": ("x.pdf", pdf, "application/pdf")})
    assert r.status_code == 403


# ------------------------------------------------------------------ cases + roles


def test_clean_case_at_l2_auto_posts_and_shows_detail(app: TestClient) -> None:
    set_level(app, "L2")
    pdf, _ = golden_pdf("005_")
    case_id = upload(app, pdf)
    detail = app.get(f"/api/cases/{case_id}").json()
    assert detail["status"] == "posted"
    assert detail["decision"] == "AUTO_APPROVE"
    assert detail["writeup"]["summary"]
    nodes = [
        e["payload"]["node"]
        for e in detail["timeline"]
        if e["event_type"] == "agent.step.completed"
    ]
    assert nodes == ["intake", "matcher", "policy", "writer", "executor"]
    assert detail["extracted"]["bank_account_number"] is None or detail["extracted"][
        "bank_account_number"
    ].startswith("•")
    assert app.get(f"/api/cases/{case_id}/file").headers["content-type"] == "application/pdf"
    listing = app.get("/api/cases").json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == case_id
    metrics = app.get("/api/metrics/summary").json()
    assert metrics["posted"] == 1 and metrics["auto_posted"] == 1


def test_clerk_cannot_approve_critical_but_owner_can(app: TestClient) -> None:
    set_level(app, "L3")
    pdf, _ = golden_pdf("085_")  # bank detail change
    case_id = upload(app, pdf)
    login(app, "clerk")
    detail = app.get(f"/api/cases/{case_id}").json()
    assert detail["status"] == "awaiting_approval"
    assert detail["permissions"]["approve"]["allowed"] is False
    assert "critical" in detail["permissions"]["approve"]["reason"]
    r = app.post(f"/api/cases/{case_id}/actions", json={"action": "approve"})
    assert r.status_code == 403 and "critical" in r.json()["detail"]
    login(app, "auditor")
    assert app.post(f"/api/cases/{case_id}/actions", json={"action": "approve"}).status_code == 403
    login(app, "owner")
    r = app.post(
        f"/api/cases/{case_id}/actions",
        json={"action": "approve", "comment": "vendor confirmed new account by phone"},
    )
    assert r.status_code == 202
    assert app.get(f"/api/cases/{case_id}").json()["status"] == "posted"
    r = app.post(f"/api/cases/{case_id}/actions", json={"action": "approve"})
    assert r.status_code == 409


def test_clerk_limit_on_amount(app: TestClient) -> None:
    set_level(app, "L1")
    manifest = json.loads((GOLDEN / "manifest.json").read_text())
    pdfs = {}
    for m in manifest:
        if m["scenario"] != "clean":
            continue
        truth = json.loads(
            (GOLDEN / "invoices" / m["file"].replace(".pdf", ".truth.json")).read_text()
        )
        total = Decimal(truth["expected_extracted"]["grand_total"])
        key = "big" if total > Decimal("200000") else "small"
        pdfs.setdefault(key, (GOLDEN / "invoices" / m["file"]).read_bytes())
    big = upload(app, pdfs["big"], "big.pdf")
    small = upload(app, pdfs["small"], "small.pdf")
    login(app, "clerk")
    assert app.get(f"/api/cases/{big}").json()["permissions"]["approve"]["allowed"] is False
    assert "limit" in app.get(f"/api/cases/{big}").json()["permissions"]["approve"]["reason"]
    assert app.post(f"/api/cases/{small}/actions", json={"action": "approve"}).status_code == 202
    assert app.get(f"/api/cases/{small}").json()["status"] == "posted"
    r = app.post(f"/api/cases/{big}/actions", json={"action": "reject", "comment": "no"})
    assert r.status_code == 403


def test_reject_requires_reason(app: TestClient) -> None:
    set_level(app, "L1")
    case_id = upload(app, golden_pdf("009_")[0])
    login(app, "owner")
    assert app.post(f"/api/cases/{case_id}/actions", json={"action": "reject"}).status_code == 422
    assert (
        app.post(
            f"/api/cases/{case_id}/actions", json={"action": "reject", "comment": "wrong buyer"}
        ).status_code
        == 202
    )
    assert app.get(f"/api/cases/{case_id}").json()["status"] == "rejected"


def test_sse_streams_agent_steps(app: TestClient) -> None:
    set_level(app, "L2")
    case_id = upload(app, golden_pdf("006_")[0])
    with app.stream("GET", f"/api/cases/{case_id}/events") as r:
        body = "".join(chunk for chunk in r.iter_text())
    assert "event: step" in body and "agent.step.completed" in body
    assert '"status": "posted"' in body


def test_audit_endpoints(app: TestClient) -> None:
    login(app, "clerk")
    assert app.get("/api/audit/verify").status_code == 403
    login(app, "auditor")
    r = app.get("/api/audit/verify")
    assert r.status_code == 200 and r.json()["ok"] is True
    items = app.get("/api/audit", params={"event_type": "auth."}).json()["items"]
    assert items and all(i["event_type"].startswith("auth.") for i in items)
    assert app.get("/api/policy").json()["policy"]["hard_cap_amount"] == "1000000.00"


# ------------------------------------------------------------------ governed memory (M7)


def _alias_invoice(number: str, qty: Decimal, inv_date: date) -> bytes:
    """Render an invoice whose description the PO doesn't recognise (an alias)."""
    sys.path.insert(0, str(REPO))
    from scripts import generate_data as g

    seed = json.loads((GOLDEN / "erp_seed.json").read_text())
    used = {
        json.loads(p.read_text())["expected_extracted"]["po_reference"]
        for p in (GOLDEN / "invoices").glob("*.truth.json")
    }
    po = next(
        p
        for p in seed["purchase_orders"]
        if p["status"] == "open"
        and p["po_number"] not in used
        and len(p["lines"]) == 1
        and Decimal(p["lines"][0]["qty_ordered"]) >= 40
    )
    v = next(x for x in seed["vendors"] if x["id"] == po["vendor_id"])
    vendor = g.Vendor(
        id=v["id"],
        code=v["code"],
        legal_name=v["legal_name"],
        gstin=v["gstin"],
        state_code=v["state_code"],
        pan=v["pan"],
        bank_name="HDFC Bank",
        bank_account_number=v["bank_account_number"],
        bank_ifsc=v["bank_ifsc"],
        payment_terms_days=v["payment_terms_days"],
        category="x",
        inv_prefix="AL",
        contact_name="Test Person",
        contact_phone="+91 9000000000",
        contact_email="ap@example.in",
        address="Pune",
    )
    pl = po["lines"][0]
    line = g.InvLine(
        1,
        None,
        "Vendor part XQ77 assorted kit",
        pl["hsn_code"],
        qty,
        pl["uom"],
        Decimal(pl["unit_price"]),
        Decimal(pl["gst_rate"]),
    )
    inv = g.Invoice(
        invoice_number=number,
        invoice_date=inv_date,
        supplier_gstin=v["gstin"],
        vendor=vendor,
        po_reference=po["po_number"],
        place_of_supply="27",
        lines=[line],
        bank_account_number=None,
        bank_ifsc=None,
        layout="B",
        with_item_codes=False,
        has_qr=False,
    )
    g.compute(inv)
    return g.render_pdf(inv, seed["buyer"]["gstin"], None), po  # type: ignore[return-value]


def test_memory_alias_learned_once_then_revoked(app: TestClient) -> None:
    set_level(app, "L2")
    (pdf1, po) = _alias_invoice("AL-0001", Decimal("8"), date(2026, 11, 1))
    case1 = upload(app, pdf1, "alias1.pdf")
    d1 = app.get(f"/api/cases/{case1}").json()
    assert d1["status"] == "awaiting_approval"
    assert "MISSING_PO" in d1["blocking_codes"]

    # The owner fixes the match by hand → re-match → clean → L2 posts it.
    r = app.post(
        f"/api/cases/{case1}/actions",
        json={
            "action": "edit",
            "comment": "XQ77 is their code for this item",
            "edits": {
                "line_overrides": [
                    {"invoice_line_no": 1, "po_number": po["po_number"], "po_line_no": 1}
                ]
            },
        },
    )
    assert r.status_code == 202, r.text
    d1 = app.get(f"/api/cases/{case1}").json()
    assert d1["status"] == "posted", d1
    proposals = app.get("/api/memory", params={"status": "proposed"}).json()["items"]
    assert len(proposals) == 1 and proposals[0]["kind"] == "description_alias"
    mem_id = proposals[0]["id"]

    # Proposed memory is NOT used: a second alias invoice still needs a human.
    (pdf2, _) = _alias_invoice("AL-0002", Decimal("4"), date(2026, 11, 12))
    case2 = upload(app, pdf2, "alias2.pdf")
    assert app.get(f"/api/cases/{case2}").json()["status"] == "awaiting_approval"

    # Clerk cannot accept memory; owner can.
    login(app, "clerk")
    assert app.post(f"/api/memory/{mem_id}/accept").status_code == 403
    login(app, "owner")
    assert app.post(f"/api/memory/{mem_id}/accept").json()["status"] == "active"

    (pdf3, _) = _alias_invoice("AL-0003", Decimal("2"), date(2026, 11, 24))
    case3 = upload(app, pdf3, "alias3.pdf")
    d3 = app.get(f"/api/cases/{case3}").json()
    assert d3["status"] == "posted", d3["blocking_codes"]
    assert [m["id"] for m in d3["applied_memory"]] == [mem_id]
    assert d3["match"]["line_matches"][0]["method"] == "memory"

    # Revoking stops it.
    assert app.post(f"/api/memory/{mem_id}/revoke").json()["status"] == "revoked"
    (pdf4, _) = _alias_invoice("AL-0004", Decimal("1"), date(2026, 12, 10))
    case4 = upload(app, pdf4, "alias4.pdf")
    d4 = app.get(f"/api/cases/{case4}").json()
    assert d4["status"] == "awaiting_approval" and d4["applied_memory"] == []
