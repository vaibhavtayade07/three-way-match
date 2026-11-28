"""Invariant §4.6 (no PII to the LLM) and the module-boundary rules in SPEC §10 / §26."""

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Settings
from app.llm.gateway import LlmError, LlmGateway, to_extracted
from app.llm.schemas import LlmExtraction
from app.pii.guard import PiiGuard

APP = Path(__file__).resolve().parents[2] / "app"

PII = {
    "bank": "50100234567890",
    "ifsc": "HDFC0001234",
    "pan": "AAPCK1234K",
    "phone": "+91 9876543210",
    "phone_bare": "9123456789",
    "email": "rajesh.kumar@kulkarnifasteners.in",
    "person": "Rajesh Kumar",
}
FIXTURE = f"""Kulkarni Fasteners Pvt Ltd                  TAX INVOICE
GSTIN: 27AAPCK1234K1Z5    PAN: {PII["pan"]}       Invoice No: KF/26-27/0042
Contact: {PII["person"]}, Phone {PII["phone"]}, Email {PII["email"]}
Alternate mobile {PII["phone_bare"]}
Bank: HDFC Bank, A/c No: {PII["bank"]}, IFSC: {PII["ifsc"]}
1 BLT-0840 Hex Bolt M8x40 Zinc Plated 73181500 1000 NOS 6.50 6,500.00 18% 585.00 585.00 0.00 7,670.00
Grand Total: 7,670.00
"""


@pytest.fixture(scope="module")
def gateway() -> LlmGateway:
    return LlmGateway("mock", Settings(llm_provider="mock"), guard=PiiGuard.create(False))


def test_prompt_sent_to_provider_contains_no_raw_pii(gateway: LlmGateway) -> None:
    gateway.mock.received_prompts.clear()  # type: ignore[union-attr]
    gateway.extract_invoice(FIXTURE, case_id=None)
    prompts = gateway.mock.received_prompts  # type: ignore[union-attr]
    assert prompts, "the provider must have been called"
    sent = "\n".join(prompts)
    assert "27AAPCK1234K1Z5" in sent, "GSTIN is a business identifier and is not masked"
    # The PAN is embedded in every GSTIN by construction; it must not appear on its own.
    sent = sent.replace("27AAPCK1234K1Z5", "<GSTIN>")
    for kind, value in PII.items():
        assert value not in sent, f"{kind} leaked to the LLM"
    assert "<BANK_ACCT_1>" in sent and "<IFSC_1>" in sent and "<PAN_1>" in sent


def test_placeholders_are_stable_within_a_case() -> None:
    session = PiiGuard.create(False).session()
    a = session.mask(f"call {PII['phone']} now")
    b = session.mask(f"again {PII['phone']}")
    assert a.split()[1] == b.split()[1] == "<PHONE_1>"


def test_masking_does_not_touch_totals_or_items() -> None:
    masked = (
        PiiGuard.create(False)
        .session()
        .mask(
            "For X Ltd - Authorised Signatory\nTotal SGST: 28,831.61\nBall Bearing 6205 2RS 84821011"
        )
    )
    assert "Total SGST: 28,831.61" in masked and "84821011" in masked


def test_writer_and_disambiguation_prompts_are_masked(gateway: LlmGateway) -> None:
    from app.domain.matching import Candidate
    from tests import factories as f

    gateway.mock.received_prompts.clear()  # type: ignore[union-attr]
    line = f.inv_line(1, f"Bolt for {PII['person']} call {PII['phone']}", "73181500", "1", "6.50")
    pl = f.po().lines[0]
    gateway.disambiguator(None)(line, [Candidate("PO-1", 1, pl, Decimal("70"))])
    assert all(PII["phone"] not in p for p in gateway.mock.received_prompts)  # type: ignore[union-attr]


def test_llm_numbers_are_parsed_as_decimal_and_bad_output_is_rejected() -> None:
    good = LlmExtraction(
        invoice_number="A1",
        invoice_date="2026-11-05",
        supplier_gstin="27AAPCK1234K1Z5",
        subtotal_taxable="1,000.00",
        grand_total="1180.00",
    )
    inv = to_extracted(good, "llm")
    assert inv is not None and inv.grand_total == Decimal("1180.00")
    assert inv.invoice_date == date(2026, 11, 5)
    assert inv.field_meta["grand_total"].confidence == Decimal("0.5")  # unreported → low
    bad = good.model_copy(update={"grand_total": "about a thousand"})
    assert to_extracted(bad, "llm") is None
    assert to_extracted(LlmExtraction(document_recognized=False), "llm") is None


def test_provider_failure_falls_back_without_crashing(monkeypatch: pytest.MonkeyPatch) -> None:
    gw = LlmGateway("mock", Settings(llm_provider="mock"), guard=PiiGuard.create(False))
    monkeypatch.setattr("app.llm.gateway.time.sleep", lambda s: None)

    def boom(*a: object, **k: object) -> None:
        raise TimeoutError("provider down")

    monkeypatch.setattr(gw, "_invoke", boom)
    assert gw.extract_invoice("text", None) is None
    writeup = gw.write_case(None, None, None, None, None)
    assert writeup.generated_by == "fallback"
    assert gw.stats.failures == 6  # 3 attempts each for extraction and summary
    with pytest.raises(LlmError):
        gw.llm_call(
            agent="x",
            prompt_name="write_case_summary",
            variables={"facts": ""},
            schema=LlmExtraction,
            case_id=None,
        )


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


PROVIDER_SDKS = (
    "anthropic",
    "langchain",
    "langchain_anthropic",
    "langchain_google_genai",
    "langchain_groq",
    "langchain_ollama",
    "openai",
    "google.generativeai",
)


def test_only_llm_package_imports_provider_sdks() -> None:
    offenders = []
    for path in APP.rglob("*.py"):
        if path.parent.name in ("llm", "prompts") and path.parent.parent.name in ("app", "llm"):
            continue
        for name in _imports(path):
            if name.split(".")[0] in {p.split(".")[0] for p in PROVIDER_SDKS}:
                offenders.append(f"{path.relative_to(APP)} imports {name}")
    assert offenders == []


def test_only_executor_writes_ledger_and_payment_status() -> None:
    offenders = []
    for path in APP.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(APP).as_posix()
        if rel in (
            "agents/executor.py",
            "erp/repository.py",
            "erp/sql_repo.py",
            "erp/memory_repo.py",
            "seed.py",
            "db/models.py",
        ):
            continue
        for needle in (
            ".post_invoice(",
            ".set_payment_status(",
            "ErpLedgerEntry(",
            "ErpPaymentStatus(",
        ):
            if needle in source:
                offenders.append(f"{rel}: {needle}")
    assert offenders == []
