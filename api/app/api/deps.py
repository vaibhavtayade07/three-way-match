"""Request-scoped dependencies: current user and role guards."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status

from app.db.models import User
from app.db.session import session_scope


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str
    role: str
    display_name: str


def current_user(request: Request) -> CurrentUser:
    uid = request.session.get("uid")
    if not uid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    with session_scope() as s:
        user = s.get(User, uuid.UUID(uid))
        if user is None:
            request.session.clear()
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session no longer valid")
        return CurrentUser(str(user.id), user.email, user.role, user.display_name)


def require_roles(*roles: str) -> Callable[[CurrentUser], CurrentUser]:
    def guard(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Role '{user.role}' may not do this (needs one of {', '.join(roles)})",
            )
        return user

    return guard


ANY_ROLE = require_roles("ap_clerk", "ap_owner", "auditor")
CLERK_OR_OWNER = require_roles("ap_clerk", "ap_owner")
OWNER = require_roles("ap_owner")
AUDITOR_OR_OWNER = require_roles("auditor", "ap_owner")
