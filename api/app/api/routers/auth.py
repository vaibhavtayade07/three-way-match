"""Session login/logout and the current user."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, current_user
from app.api.limits import limiter
from app.audit.log import AuditLog
from app.auth import verify_password
from app.config import get_settings
from app.db.models import User
from app.db.session import session_scope

router = APIRouter(tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


def _user_out(u: CurrentUser) -> dict[str, str]:
    return {"id": u.id, "email": u.email, "role": u.role, "display_name": u.display_name}


@router.post("/auth/login")
@limiter.limit("10/minute")
def login(request: Request, body: LoginIn) -> dict[str, object]:
    with session_scope() as s:
        user = s.execute(
            select(User).where(User.email == body.email.lower().strip())
        ).scalar_one_or_none()
        ok = user is not None and verify_password(user.password_hash, body.password)
        if not ok or user is None:
            AuditLog().record("auth.login_failed", body.email.lower().strip()[:200], None, {})
            raise HTTPException(401, "Invalid email or password")
        request.session.clear()
        request.session["uid"] = str(user.id)
        out = CurrentUser(str(user.id), user.email, user.role, user.display_name)
    AuditLog().record("auth.login", out.email, None, {"role": out.role})
    return {"user": _user_out(out)}


@router.post("/auth/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: CurrentUser = Depends(current_user)) -> dict[str, object]:
    return {"user": _user_out(user), "demo_mode": get_settings().demo_mode}


@router.get("/auth/demo-users")
def demo_users() -> dict[str, object]:
    """Login hint shown only when DEMO_MODE=true. Never returns passwords."""
    if not get_settings().demo_mode:
        return {"demo_mode": False, "users": []}
    return {
        "demo_mode": True,
        "users": [
            {"email": "clerk@demo.local", "role": "ap_clerk"},
            {"email": "owner@demo.local", "role": "ap_owner"},
            {"email": "auditor@demo.local", "role": "auditor"},
        ],
        "password_hint": "the DEMO_PASSWORD from your .env (default: change-me)",
    }
