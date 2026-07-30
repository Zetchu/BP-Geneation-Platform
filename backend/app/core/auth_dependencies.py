"""
FastAPI dependencies for resolving the current user.

Two auth modes coexist:

  1. **JWT auth** — production path. The browser sends an HttpOnly cookie
     (`bpas_jwt`) signed with `JWT_SECRET`. We decode it, fetch the
     :User from Neo4j, and return a `CurrentUser` model.

  2. **Service auth** — dev/script path. When `ENABLE_SERVICE_AUTH=True`,
     callers may identify themselves by sending:
       - `X-API-Key: <STUDIO_API_KEY>` (already present in the project)
       - PLUS one of: `X-Entrepreneur-Id`, `X-Investor-Id`, or
         `X-Admin-Id`
     The dependency synthesises a `CurrentUser` from the headers (no
     :User node lookup needed).

Resolution order: JWT → service auth → unauth.

Usage:
  - `Depends(current_user_optional)` returns `Optional[CurrentUser]`.
  - `Depends(current_user)` raises 401 if neither auth mode matches.
  - `Depends(require_role("admin"))` raises 403 on role mismatch.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings
from app.services.auth_service import decode_jwt, get_auth_service

logger = logging.getLogger(__name__)


@dataclass
class CurrentUser:
    """Minimal identity bundle for guarded routes."""

    id: str
    role: str
    email: Optional[str] = None  # always present for JWT, None for service auth
    profile_id: Optional[str] = None  # entrepreneur_id or investor_id; None for admin
    profile_label: Optional[str] = None  # "Entrepreneur" | "Investor" | None
    auth_mode: str = "jwt"  # "jwt" | "service"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_entrepreneur(self) -> bool:
        return self.role == "entrepreneur"

    @property
    def is_investor(self) -> bool:
        return self.role == "investor"


# ─── core resolvers ─────────────────────────────────────────────────────


async def _from_jwt(request: Request) -> Optional[CurrentUser]:
    token = request.cookies.get(settings.jwt_cookie_name)
    if not token:
        # Also accept Bearer (useful for non-browser callers that prefer it)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        return None
    claims = decode_jwt(token)
    if not claims or "sub" not in claims:
        return None
    user_id = claims["sub"]
    # Fetch from DB to pick up profile linkage and confirm the user still exists.
    record = await get_auth_service().get_user_by_id(user_id)
    if not record:
        return None
    return CurrentUser(
        id=record["id"],
        role=record["role"],
        email=record.get("email"),
        profile_id=record.get("profile_id"),
        profile_label=record.get("profile_label"),
        auth_mode="jwt",
    )


def _from_service_headers(request: Request) -> Optional[CurrentUser]:
    if not settings.enable_service_auth:
        return None
    # API key gate first
    if settings.studio_api_key:
        if request.headers.get("X-API-Key") != settings.studio_api_key:
            return None
    # Identify the actor via the legacy headers
    actor_type = (request.headers.get("X-Actor-Type") or "").lower()
    ent = request.headers.get("X-Entrepreneur-Id")
    inv = request.headers.get("X-Investor-Id")
    adm = request.headers.get("X-Admin-Id")
    if adm:
        return CurrentUser(id=adm, role="admin", auth_mode="service")
    if (actor_type == "investor" or (inv and not ent)) and inv:
        return CurrentUser(
            id=f"service:{inv}",
            role="investor",
            profile_id=inv,
            profile_label="Investor",
            auth_mode="service",
        )
    if ent:
        return CurrentUser(
            id=f"service:{ent}",
            role="entrepreneur",
            profile_id=ent,
            profile_label="Entrepreneur",
            auth_mode="service",
        )
    return None


# ─── dependencies ───────────────────────────────────────────────────────


async def current_user_optional(request: Request) -> Optional[CurrentUser]:
    """Returns the current user or None — for routes that work either way."""
    user = await _from_jwt(request)
    if user is not None:
        return user
    return _from_service_headers(request)


async def current_user(request: Request) -> CurrentUser:
    """Raises 401 if no auth identifies the caller."""
    user = await current_user_optional(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    return user


def require_role(*roles: str):
    """Returns a dependency that raises 403 on role mismatch."""
    role_set = set(roles)

    async def _dep(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in role_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted on this endpoint",
            )
        return user

    return _dep


async def require_investor_access(
    investor_id: str, user: CurrentUser = Depends(current_user)
) -> CurrentUser:
    """Path-scoped guard: the caller must BE the investor in the URL.

    FastAPI binds ``investor_id`` from the route's path parameter. Admins
    bypass (profile_id is None for them — same rule as investor_storage's
    _check_access, which this generalises).
    """
    if user.is_admin:
        return user
    if user.is_investor and user.profile_id == investor_id:
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorised for this investor",
    )


async def require_entrepreneur_access(
    entrepreneur_id: str, user: CurrentUser = Depends(current_user)
) -> CurrentUser:
    """Path-scoped guard: the caller must BE the entrepreneur in the URL."""
    if user.is_admin:
        return user
    if user.is_entrepreneur and user.profile_id == entrepreneur_id:
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorised for this entrepreneur",
    )
