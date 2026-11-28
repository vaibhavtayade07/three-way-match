"""Dependencies injected into the graph nodes, plus the audit-wrapped node helper."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.agents.state import CaseState
from app.audit.log import AuditLog
from app.config import Settings
from app.domain.policy import parse_policy
from app.erp.repository import ErpRepository
from app.llm.gateway import LlmGateway
from app.memory.service import MemoryService
from app.schemas.models import Policy
from app.services.cases import CaseStore
from app.services.files import FileStore

AGENT_ID = "agent:three-way-match"


class PolicyProvider(Protocol):
    def __call__(self) -> tuple[Policy, str]: ...


def file_policy_provider(path: str) -> PolicyProvider:
    """Reads the policy file on every call so the Executor re-check sees the current policy."""

    def provide() -> tuple[Policy, str]:
        return parse_policy(Path(path).read_text(encoding="utf-8"))

    return provide


@dataclass
class AgentDeps:
    repo: ErpRepository
    store: CaseStore
    audit: AuditLog
    gateway: LlmGateway
    memory: MemoryService
    policy: PolicyProvider
    files: FileStore
    settings: Settings


Node = Callable[[CaseState], dict[str, Any]]


def audited(
    deps: AgentDeps, name: str, fn: Callable[[CaseState], tuple[dict[str, Any], dict[str, Any]]]
) -> Any:
    """Wrap a node: one audit event in, one out (with duration, model and a summary)."""
    actor = f"{AGENT_ID}/{name}"

    def node(state: CaseState) -> dict[str, Any]:
        case_id = state["case_id"]
        deps.audit.record("agent.step.started", actor, case_id, {"node": name})
        started = time.perf_counter()
        calls_before = deps.gateway.stats.calls
        try:
            update, summary = fn(state)
        except Exception as exc:
            deps.audit.record(
                "agent.step.failed",
                actor,
                case_id,
                {"node": name, "error": type(exc).__name__, "detail": str(exc)[:300]},
            )
            raise
        llm_calls = deps.gateway.stats.calls - calls_before
        deps.audit.record(
            "agent.step.completed",
            actor,
            case_id,
            {
                "node": name,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "model": deps.gateway.model if llm_calls else None,
                "llm_calls": llm_calls,
                "summary": summary,
            },
        )
        return update

    node.__name__ = name
    return node
