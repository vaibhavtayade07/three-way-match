"""Policy agent (A): pure policy decision. No LLM."""

from __future__ import annotations

from typing import Any

from app.agents.deps import AgentDeps
from app.agents.matcher import memory_refs
from app.agents.state import CaseState, dump, get_model
from app.domain.policy import decide
from app.schemas.models import MatchResult


def make_policy(deps: AgentDeps) -> Any:
    def policy_node(state: CaseState) -> tuple[dict[str, Any], dict[str, Any]]:
        case_id = state["case_id"]
        deps.store.set_status(case_id, "deciding")
        policy, policy_hash = deps.policy()
        match = get_model(state, "match", MatchResult)
        assert match is not None
        decision = decide(match, policy, state["autonomy_level"], policy_hash, memory_refs(state))
        deps.store.save_decision(case_id, decision)
        return (
            {"decision": dump(decision)},
            {
                "outcome": decision.outcome.value,
                "auto_execute": decision.auto_execute,
                "rule": decision.rule,
                "required_approver_role": decision.required_approver_role,
            },
        )

    return policy_node
