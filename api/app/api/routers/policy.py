"""Current AP policy and its hash."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import ANY_ROLE, CurrentUser
from app.config import get_settings
from app.domain.policy import parse_policy

router = APIRouter(tags=["policy"])


@router.get("/policy")
def get_policy(user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, Any]:
    text = Path(get_settings().policy_path).read_text(encoding="utf-8")
    policy, digest = parse_policy(text)
    return {"policy": policy.model_dump(mode="json"), "hash": digest, "yaml": text}
