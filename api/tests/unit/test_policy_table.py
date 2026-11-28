"""Policy engine: every exception code × every autonomy level (SPEC §8)."""

from decimal import Decimal

import pytest

from app.domain.policy import decide, parse_policy, required_approver
from app.schemas.models import DecisionOutcome, ExceptionCode, ExceptionItem, MatchResult
from tests import factories as f

POLICY, HASH = f.policy()
LEVELS = ("L0", "L1", "L2", "L3")

# code -> severities it can take (SPEC §7)
SEVERITIES = {
    "PRICE_VARIANCE": ["minor", "major"],
    "QTY_OVER_BILLED": ["major"],
    "PARTIAL_DELIVERY": ["info"],
    "REJECTED_GOODS_BILLED": ["major"],
    "TAX_RATE_MISMATCH": ["major"],
    "TAX_SPLIT_ERROR": ["major"],
    "ARITHMETIC_ERROR": ["minor", "major"],
    "QR_TEXT_MISMATCH": ["major"],
    "UNMATCHED_LINE": ["major"],
    "MISSING_GRN": ["major"],
    "MISSING_PO": ["critical"],
    "DUPLICATE_INVOICE": ["critical"],
    "VENDOR_MISMATCH": ["critical"],
    "BANK_DETAIL_CHANGE": ["critical"],
    "EXTRACTION_UNCERTAIN": ["critical"],
    "AMOUNT_ABOVE_CAP": ["critical"],
}
CASES = [(c, s, lvl) for c, sevs in SEVERITIES.items() for s in sevs for lvl in LEVELS]


def test_catalogue_is_complete() -> None:
    assert set(SEVERITIES) == {c.value for c in ExceptionCode}


def expected(code: str, severity: str, level: str) -> tuple[DecisionOutcome, bool]:
    if level == "L0":
        return DecisionOutcome.OBSERVED, False
    if severity == "critical":
        if code in ("DUPLICATE_INVOICE", "MISSING_PO"):
            return DecisionOutcome.REJECT_RECOMMENDED, False
        return DecisionOutcome.HOLD_FOR_REVIEW, False
    if severity == "major":
        return DecisionOutcome.HOLD_FOR_REVIEW, False
    if severity == "minor":
        return DecisionOutcome.APPROVE_WITH_NOTE, level == "L3"
    return DecisionOutcome.AUTO_APPROVE, level in ("L2", "L3")


@pytest.mark.parametrize(("code", "severity", "level"), CASES)
def test_every_exception_at_every_level(code: str, severity: str, level: str) -> None:
    match = MatchResult(
        grand_total=Decimal("1000"),
        exceptions=[ExceptionItem(code=ExceptionCode(code), severity=severity, message="x")],
    )  # type: ignore[arg-type]
    decision = decide(match, POLICY, level, HASH)  # type: ignore[arg-type]
    outcome, auto = expected(code, severity, level)
    assert decision.outcome == outcome
    assert decision.auto_execute is auto
    assert decision.policy_hash == HASH
    if code in POLICY.critical_exceptions:
        assert decision.auto_execute is False  # invariant §4.3, at every level
        if level != "L0":
            assert decision.required_approver_role == "ap_owner"


@pytest.mark.parametrize("level", LEVELS)
def test_clean_match(level: str) -> None:
    decision = decide(MatchResult(grand_total=Decimal("1000")), POLICY, level, HASH)  # type: ignore[arg-type]
    assert decision.auto_execute is (level in ("L2", "L3"))
    assert decision.outcome == (
        DecisionOutcome.OBSERVED if level == "L0" else DecisionOutcome.AUTO_APPROVE
    )


def test_critical_beats_minor_at_l3() -> None:
    match = MatchResult(
        grand_total=Decimal("1000"),
        exceptions=[
            ExceptionItem(code=ExceptionCode.PRICE_VARIANCE, severity="minor", message="x"),
            ExceptionItem(code=ExceptionCode.BANK_DETAIL_CHANGE, severity="critical", message="x"),
        ],
    )
    decision = decide(match, POLICY, "L3", HASH)
    assert decision.auto_execute is False
    assert decision.outcome == DecisionOutcome.HOLD_FOR_REVIEW


def test_approver_role_by_amount() -> None:
    small = MatchResult(grand_total=Decimal("200000.00"))
    large = MatchResult(grand_total=Decimal("200000.01"))
    assert required_approver(small, POLICY) == "ap_clerk"
    assert required_approver(large, POLICY) == "ap_owner"


def test_policy_parse_has_no_floats_and_stable_hash() -> None:
    text = (f.REPO / "policy" / "ap_policy.yaml").read_text(encoding="utf-8")
    p1, h1 = parse_policy(text)
    p2, h2 = parse_policy(text)
    assert h1 == h2 and len(h1) == 64
    assert isinstance(p1.price_tolerance_pct, Decimal)
    assert p1 == p2
    _, h3 = parse_policy(text + "\n# changed\n")
    assert h3 != h1
