"""Agent identity and the autonomy dial (SPEC §3, §6)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import ANY_ROLE, OWNER, CurrentUser
from app.audit.log import append_event
from app.db.models import AgentProfile, AuditEvent, User
from app.db.session import session_scope

router = APIRouter(tags=["agent"])

LEVELS = {
    "L0": ("Observe", "Agents run matching and write findings. No posting, no emails."),
    "L1": ("Suggest", "Agents prepare the decision and posting; every case waits for a human."),
    "L2": ("Act and notify", "Clean matches post automatically and the owner is notified."),
    "L3": (
        "Act within policy",
        "Clean matches and minor in-tolerance exceptions post automatically.",
    ),
    "L4": ("Full autonomy", "Not enabled: requires 90 days at L3 with zero overturned decisions."),
}


def _profile_out() -> dict[str, object]:
    with session_scope() as s:
        p = s.get(AgentProfile, 1)
        if p is None:
            raise HTTPException(404, "Agent profile missing; run the seed")
        owner = s.get(User, p.owner_user_id)
        return {
            "agent_id": p.agent_id,
            "name": p.name,
            "description": p.description,
            "owner": {
                "email": owner.email if owner else None,
                "display_name": owner.display_name if owner else None,
            },
            "autonomy_level": p.autonomy_level,
            "updated_at": p.updated_at.isoformat(),
            "levels": [
                {"level": k, "name": v[0], "description": v[1], "enabled": k != "L4"}
                for k, v in LEVELS.items()
            ],
        }


@router.get("/agent")
def get_agent(user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, object]:
    return _profile_out()


class AutonomyIn(BaseModel):
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    reason: str = Field(min_length=5, max_length=500)


@router.put("/agent/autonomy")
def set_autonomy(body: AutonomyIn, user: CurrentUser = Depends(OWNER)) -> dict[str, object]:
    if body.level == "L4":
        raise HTTPException(400, LEVELS["L4"][1])
    with session_scope() as s:
        p = s.get(AgentProfile, 1)
        if p is None:
            raise HTTPException(404, "Agent profile missing")
        previous = p.autonomy_level
        p.autonomy_level = body.level
        append_event(
            s,
            "autonomy.changed",
            user.email,
            None,
            {"from": previous, "to": body.level, "reason": body.reason},
        )
    return _profile_out()


@router.get("/agent/autonomy/history")
def autonomy_history(user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, object]:
    with session_scope() as s:
        rows = (
            s.execute(
                select(AuditEvent)
                .where(AuditEvent.event_type.in_(("autonomy.changed", "agent.created")))
                .order_by(AuditEvent.id.desc())
                .limit(100)
            )
            .scalars()
            .all()
        )
        return {
            "items": [
                {"ts": r.ts.isoformat(), "actor": r.actor, "event_type": r.event_type, **r.payload}
                for r in rows
            ]
        }
