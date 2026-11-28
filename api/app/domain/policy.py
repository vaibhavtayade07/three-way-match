"""Policy loading and the pure decision function (SPEC §8)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import yaml

from app.schemas.models import (
    AutonomyLevel,
    Decision,
    DecisionOutcome,
    MatchResult,
    MemoryRef,
    Policy,
)

REJECT_CODES = frozenset({"DUPLICATE_INVOICE", "MISSING_PO"})


class _DecimalLoader(yaml.SafeLoader):
    """SafeLoader that builds Decimal from the literal scalar text, so no float is ever created."""


def _decimal_constructor(loader: yaml.SafeLoader, node: yaml.Node) -> Decimal:
    return Decimal(str(loader.construct_scalar(node)).replace("_", ""))  # type: ignore[arg-type]


_DecimalLoader.add_constructor("tag:yaml.org,2002:float", _decimal_constructor)


def parse_policy(text: str) -> tuple[Policy, str]:
    """Parse policy YAML text. Returns (policy, sha256 hex of the exact bytes)."""
    raw: dict[str, Any] = yaml.load(text, Loader=_DecimalLoader)  # noqa: S506 (SafeLoader subclass)
    # Integers in the YAML (e.g. "hard_cap_amount: 1000000") still need converting.
    for key in (
        "price_tolerance_pct",
        "price_tolerance_abs",
        "arithmetic_tolerance_abs",
        "min_extraction_confidence",
        "clerk_approval_limit",
        "hard_cap_amount",
    ):
        raw[key] = Decimal(str(raw[key]))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return Policy.model_validate(raw), digest


def required_approver(match: MatchResult, policy: Policy) -> str:
    """Owner for any critical exception or totals above the clerk limit; otherwise clerk."""
    critical = any(
        e.code.value in policy.critical_exceptions or e.severity == "critical"
        for e in match.exceptions
    )
    if critical or match.grand_total > policy.clerk_approval_limit:
        return "ap_owner"
    return "ap_clerk"


def decide(
    match: MatchResult,
    policy: Policy,
    autonomy_level: AutonomyLevel,
    policy_hash: str,
    applied_memory: Sequence[MemoryRef] = (),
) -> Decision:
    """Map a match result + policy + autonomy level to a Decision. Pure and total.

    ``applied_memory`` is accepted for traceability only: memory can never change the
    outcome of a hard rule (invariant §4.8). Tolerance hints were already applied,
    tighten-only, inside the matcher.
    """
    del applied_memory
    codes = sorted({e.code.value for e in match.exceptions if e.severity != "info"})
    critical = sorted(
        {
            e.code.value
            for e in match.exceptions
            if e.code.value in policy.critical_exceptions or e.severity == "critical"
        }
    )
    major = sorted({e.code.value for e in match.exceptions if e.severity == "major"})
    minor = sorted({e.code.value for e in match.exceptions if e.severity == "minor"})
    approver = required_approver(match, policy)
    common = {
        "autonomy_level": autonomy_level,
        "policy_version": policy.version,
        "policy_hash": policy_hash,
        "blocking_codes": codes,
    }

    if autonomy_level == "L0":
        return Decision(
            outcome=DecisionOutcome.OBSERVED,
            auto_execute=False,
            rule="autonomy.L0_observe",
            reason="Autonomy L0: findings recorded, nothing is posted.",
            required_approver_role=None,
            **common,
        )
    if critical:
        outcome = (
            DecisionOutcome.REJECT_RECOMMENDED
            if REJECT_CODES.intersection(critical)
            else DecisionOutcome.HOLD_FOR_REVIEW
        )
        return Decision(
            outcome=outcome,
            auto_execute=False,
            rule="policy.critical_exceptions",
            reason="Critical exception(s) "
            + ", ".join(critical)
            + " always require the owner, at every autonomy level.",
            required_approver_role="ap_owner",
            **common,
        )
    if major:
        return Decision(
            outcome=DecisionOutcome.HOLD_FOR_REVIEW,
            auto_execute=False,
            rule="policy.major_exception",
            reason="Major exception(s) " + ", ".join(major) + " need human review.",
            required_approver_role=approver,
            **common,
        )
    if minor:
        auto = autonomy_level == "L3"
        return Decision(
            outcome=DecisionOutcome.APPROVE_WITH_NOTE,
            auto_execute=auto,
            rule="policy.within_tolerance",
            reason="Only minor exception(s) within tolerance: "
            + ", ".join(minor)
            + (
                ". L3 posts automatically with a note."
                if auto
                else f". Autonomy {autonomy_level} requires a human to approve."
            ),
            required_approver_role=None if auto else approver,
            **common,
        )
    auto = autonomy_level in ("L2", "L3")
    return Decision(
        outcome=DecisionOutcome.AUTO_APPROVE,
        auto_execute=auto,
        rule="policy.clean_match",
        reason="Clean three-way match."
        + (
            " Posted automatically; owner notified."
            if auto
            else f" Autonomy {autonomy_level} requires a human to approve."
        ),
        required_approver_role=None if auto else approver,
        **common,
    )
