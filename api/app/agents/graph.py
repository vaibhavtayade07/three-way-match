"""Explicit StateGraph with deterministic conditional edges (SPEC §9.2). No LLM supervisor."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.deps import AGENT_ID, AgentDeps, audited
from app.agents.executor import make_executor
from app.agents.intake import make_intake
from app.agents.matcher import make_matcher
from app.agents.policy_agent import make_policy
from app.agents.state import CaseState, dump, get_model
from app.agents.writer import make_writer
from app.schemas.models import (
    Decision,
    ErpContext,
    ExecutionResult,
    ExtractedInvoice,
    HumanAction,
    MatchResult,
)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------- routing (pure)


def route_after_intake(state: CaseState) -> str:
    return "matcher" if state.get("extracted") else "writer"


def route_after_writer(state: CaseState) -> str:
    if state["autonomy_level"] == "L0":
        return "record"
    decision = state.get("decision")
    if decision and decision.get("auto_execute"):
        return "executor"
    return "human_review"


def route_after_human(state: CaseState) -> str:
    action = (state.get("human_action") or {}).get("action")
    if action == "approve":
        return "executor"
    if action == "edit" and state.get("extracted"):
        return "matcher"
    return "record"


# ---------------------------------------------------------------------- human review + record


def _propose_memories(deps: AgentDeps, state: CaseState, action: HumanAction) -> list[int]:
    """A human correction proposes memory; the owner must accept it before it is used."""
    if action.edits is None:
        return []
    inv = get_model(state, "extracted", ExtractedInvoice)
    ctx = get_model(state, "erp_context", ErpContext)
    vendor_id = ctx.vendor.id if ctx and ctx.vendor else None
    owner = deps.settings.agent_owner_email
    created: list[int] = []
    po_lines = {
        (po.po_number, pl.line_no): pl
        for po in (ctx.purchase_orders if ctx else [])
        for pl in po.lines
    }
    for ov in action.edits.line_overrides:
        line = next(
            (ln for ln in (inv.lines if inv else []) if ln.line_no == ov.invoice_line_no), None
        )
        pl = po_lines.get((ov.po_number, ov.po_line_no))
        if line is None or pl is None or vendor_id is None:
            continue
        mid = deps.memory.propose(
            kind="description_alias",
            scope="vendor",
            vendor_id=vendor_id,
            content={"alias": line.description, "item_code": pl.item_code},
            case_id=state["case_id"],
            created_by=action.user_email,
            owner=owner,
        )
        if mid is not None:
            created.append(mid)
    for field_name, value in action.edits.field_overrides.items():
        mid = deps.memory.propose(
            kind="extraction_hint",
            scope="vendor" if vendor_id else "global",
            vendor_id=vendor_id,
            content={
                "field": field_name,
                "hint": f"A reviewer corrected '{field_name}' to '{value}' for this supplier; "
                "read this field carefully.",
            },
            case_id=state["case_id"],
            created_by=action.user_email,
            owner=owner,
        )
        if mid is not None:
            created.append(mid)
    return created


def make_human_review(deps: AgentDeps) -> Any:
    def human_review(state: CaseState) -> dict[str, Any]:
        case_id = state["case_id"]
        decision = get_model(state, "decision", Decision)
        match = get_model(state, "match", MatchResult)
        case = deps.store.get(case_id)
        if case is not None and case.status != "awaiting_approval":
            reason = (
                decision.reason if decision else "Extraction failed; the document needs a human."
            )
            deps.store.set_status(case_id, "awaiting_approval", waiting_reason=reason)
            deps.audit.record(
                "case.awaiting_approval",
                f"{AGENT_ID}/policy",
                case_id,
                {
                    "required_approver_role": decision.required_approver_role
                    if decision
                    else "ap_owner",
                    "reason": reason,
                },
            )
        raw = interrupt(
            {
                "case_id": case_id,
                "decision": dump(decision),
                "exceptions": [
                    f"{e.code.value}:{e.severity}" for e in (match.exceptions if match else [])
                ],
            }
        )
        action = HumanAction.model_validate(raw)
        deps.store.save_human_action(case_id, action)
        deps.audit.record(
            "human.action",
            action.user_email,
            case_id,
            {
                "action": action.action,
                "role": action.user_role,
                "comment": action.comment,
                "edits": action.edits.model_dump(mode="json") if action.edits else None,
            },
        )
        if action.action == "approve":
            deps.store.set_status(case_id, "approved")
        proposed = _propose_memories(deps, state, action) if action.action == "edit" else []
        update: dict[str, Any] = {"human_action": dump(action)}
        if action.action == "edit":
            update.update({"decision": None, "writeup": None, "execution": None})
            if proposed:
                deps.audit.record(
                    "memory.proposals_created", f"{AGENT_ID}", case_id, {"memory_ids": proposed}
                )
        return update

    return human_review


def make_record(deps: AgentDeps) -> Any:
    def record(state: CaseState) -> dict[str, Any]:
        case_id = state["case_id"]
        execution = get_model(state, "execution", ExecutionResult)
        action = get_model(state, "human_action", HumanAction)
        error = None
        if execution is not None and (execution.posted or execution.already_posted):
            status = "posted"
        elif execution is not None:
            status, error = "failed", execution.blocked_reason
        elif action is not None and action.action == "reject":
            status = "rejected"
        elif state["autonomy_level"] == "L0":
            status = "observed"
        else:
            status = "rejected" if action is not None else "failed"
        deps.store.set_status(case_id, status, error=error)
        deps.audit.record(
            "case.closed", f"{AGENT_ID}/record", case_id, {"status": status, "error": error}
        )
        return {}

    return record


# ---------------------------------------------------------------------- build


def build_graph(deps: AgentDeps) -> StateGraph:  # type: ignore[type-arg]
    g = StateGraph(CaseState)
    g.add_node("intake", audited(deps, "intake", make_intake(deps)))
    g.add_node("matcher", audited(deps, "matcher", make_matcher(deps)))
    g.add_node("policy", audited(deps, "policy", make_policy(deps)))
    g.add_node("writer", audited(deps, "writer", make_writer(deps)))
    g.add_node("executor", audited(deps, "executor", make_executor(deps)))
    g.add_node("human_review", make_human_review(deps))
    g.add_node("record", make_record(deps))

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", route_after_intake, ["matcher", "writer"])
    g.add_edge("matcher", "policy")
    g.add_edge("policy", "writer")
    g.add_conditional_edges("writer", route_after_writer, ["executor", "record", "human_review"])
    g.add_conditional_edges("human_review", route_after_human, ["executor", "matcher", "record"])
    g.add_edge("executor", "record")
    g.add_edge("record", END)
    return g


class GraphRunner:
    """Starts and resumes case graphs. ``thread_id = case_id`` (SPEC §9.4)."""

    def __init__(self, deps: AgentDeps, checkpointer: Any) -> None:
        self.deps = deps
        self.graph = build_graph(deps).compile(checkpointer=checkpointer)

    @staticmethod
    def config(case_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": case_id}, "recursion_limit": 50}

    def _run(self, case_id: str, payload: Any) -> None:
        try:
            self.graph.invoke(payload, self.config(case_id))
        except Exception as exc:
            log.exception("case %s failed", case_id)
            self.deps.store.set_status(
                case_id, "failed", error=f"{type(exc).__name__}: {exc}"[:500]
            )
            self.deps.audit.record(
                "case.failed",
                AGENT_ID,
                case_id,
                {"error": type(exc).__name__, "detail": str(exc)[:300]},
            )

    def start(
        self, case_id: str, invoice_file_id: str, autonomy_level: str, policy_hash: str
    ) -> None:
        self.deps.audit.record(
            "case.started",
            AGENT_ID,
            case_id,
            {"autonomy_level": autonomy_level, "policy_hash": policy_hash},
        )
        initial: CaseState = {
            "case_id": case_id,
            "invoice_file_id": invoice_file_id,
            "autonomy_level": autonomy_level,  # type: ignore[typeddict-item]
            "policy_version_hash": policy_hash,
            "extracted": None,
            "erp_context": None,
            "match": None,
            "applied_memory": [],
            "decision": None,
            "writeup": None,
            "human_action": None,
            "execution": None,
            "errors": [],
        }
        self._run(case_id, initial)

    def resume(self, case_id: str, action: HumanAction) -> None:
        self._run(case_id, Command(resume=action.model_dump(mode="json")))

    def continue_run(self, case_id: str) -> None:
        """Continue a run that was interrupted by a crash (not by human review)."""
        self._run(case_id, None)

    def is_waiting_for_human(self, case_id: str) -> bool:
        snapshot = self.graph.get_state(self.config(case_id))
        return bool(snapshot.next) and "human_review" in snapshot.next

    def state(self, case_id: str) -> dict[str, Any]:
        return dict(self.graph.get_state(self.config(case_id)).values)
