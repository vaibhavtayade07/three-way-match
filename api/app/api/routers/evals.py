"""Latest evaluation report (written by scripts/run_eval.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import ANY_ROLE, CurrentUser
from app.config import get_settings

router = APIRouter(tags=["evals"])


@router.get("/evals/latest")
def latest(user: CurrentUser = Depends(ANY_ROLE)) -> dict[str, Any]:
    path = Path(get_settings().eval_report_path)
    if not path.exists():
        raise HTTPException(404, "No eval report yet; run `make eval`")
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return report
