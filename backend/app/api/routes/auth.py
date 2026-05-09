"""
Auth routes.

  POST /auth/signup   — create a new :User + (optionally) a profile
  POST /auth/login    — verify credentials + set JWT cookie
  POST /auth/logout   — clear JWT cookie
  GET  /auth/me       — return the current user + profile
  PATCH /auth/me/password — change the current user's password

Signup creates the matching profile node alongside the :User in one
transaction:
  - role=entrepreneur → also creates an :Entrepreneur with name/company/...
  - role=investor     → also creates an :Investor with name/firm/...
  - role=admin        → :User only, no profile

Admin signup is blocked unless `ENABLE_SERVICE_AUTH=True` and the request
carries the API key. (Admins should be provisioned manually for v1.)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from app.core.auth_dependencies import CurrentUser, current_user
from app.core.config import settings
from app.services.auth_service import get_auth_service, issue_jwt
from app.services.entrepreneur_service import entrepreneur_service
from app.services.investor_service import get_investor_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Auth"])


# ─── models ─────────────────────────────────────────────────────────────


class SignupPayload(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    role: str  # 'entrepreneur' | 'investor' | 'admin'
    # Profile fields (optional depending on role)
    name: Optional[str] = None
    company: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None
    firm: Optional[str] = None
    thesis_md: Optional[str] = None


class LoginPayload(BaseModel):
    email: EmailStr
    password: str


class ChangePasswordPayload(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6, max_length=128)


# ─── helpers ────────────────────────────────────────────────────────────


def _set_jwt_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.jwt_cookie_name,
        value=token,
        max_age=settings.jwt_expiry_seconds,
        httponly=True,
        secure=settings.jwt_cookie_secure,
        samesite=settings.jwt_cookie_samesite,
        path="/",
    )


def _clear_jwt_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.jwt_cookie_name,
        path="/",
        httponly=True,
        secure=settings.jwt_cookie_secure,
        samesite=settings.jwt_cookie_samesite,
    )


# ─── endpoints ──────────────────────────────────────────────────────────


@router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(payload: SignupPayload, request: Request, response: Response):
    if payload.role not in ("entrepreneur", "investor", "admin"):
        raise HTTPException(400, f"Invalid role '{payload.role}'")

    # Admin signup is dev-only. In production, set ENABLE_SERVICE_AUTH=false
    # which blocks this entirely; admins must be provisioned out-of-band
    # (e.g. via a Cypher seed). When STUDIO_API_KEY is set, callers must
    # also supply X-API-Key matching it, to keep dev environments behind a
    # tunnel safe.
    if payload.role == "admin":
        if not settings.enable_service_auth:
            raise HTTPException(403, "Admin signup is disabled in production mode")
        if (
            settings.studio_api_key
            and request.headers.get("X-API-Key") != settings.studio_api_key
        ):
            raise HTTPException(403, "Admin signup requires the service API key")

    # Build profile if applicable
    profile_id: Optional[str] = None
    profile_label: Optional[str] = None

    if payload.role == "entrepreneur":
        if not payload.name:
            raise HTTPException(400, "Entrepreneur signup requires a name")
        profile = await entrepreneur_service.create_entrepreneur(
            name=payload.name,
            email=payload.email,
            company=payload.company,
            industry=payload.industry,
            description=payload.description,
        )
        if not profile:
            raise HTTPException(500, "Failed to create entrepreneur profile")
        profile_id = profile["id"]
        profile_label = "Entrepreneur"
    elif payload.role == "investor":
        if not payload.name:
            raise HTTPException(400, "Investor signup requires a name")
        profile = await get_investor_service().create_investor(
            name=payload.name,
            email=payload.email,
            firm=payload.firm,
            thesis_md=payload.thesis_md,
        )
        if not profile:
            raise HTTPException(500, "Failed to create investor profile")
        profile_id = profile["id"]
        profile_label = "Investor"

    try:
        user = await get_auth_service().create_user(
            email=payload.email,
            password=payload.password,
            role=payload.role,
            profile_id=profile_id,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    if user is None:
        raise HTTPException(500, "Failed to create user")

    token = issue_jwt(user["id"], user["email"], user["role"])
    _set_jwt_cookie(response, token)

    return {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "role": user["role"],
            "profile_id": profile_id,
            "profile_label": profile_label,
        }
    }


@router.post("/login")
async def login(payload: LoginPayload, response: Response):
    user = await get_auth_service().authenticate(payload.email, payload.password)
    if not user:
        raise HTTPException(401, "Invalid email or password")
    token = issue_jwt(user["id"], user["email"], user["role"])
    _set_jwt_cookie(response, token)
    return {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "role": user["role"],
            "profile_id": user.get("profile_id"),
            "profile_label": user.get("profile_label"),
        }
    }


@router.post("/logout")
async def logout(response: Response):
    _clear_jwt_cookie(response)
    return {"ok": True}


@router.get("/me")
async def me(user: CurrentUser = Depends(current_user)):
    out: Dict[str, Any] = {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "profile_id": user.profile_id,
        "profile_label": user.profile_label,
        "auth_mode": user.auth_mode,
    }
    # If we have a profile, hydrate a few useful fields for the FE
    if user.profile_label == "Entrepreneur" and user.profile_id:
        ent = await entrepreneur_service.get_entrepreneur(user.profile_id)
        if ent:
            out["profile"] = {
                "id": ent.get("id"),
                "name": ent.get("name"),
                "company": ent.get("company"),
                "industry": ent.get("industry"),
                "description": ent.get("description"),
            }
    elif user.profile_label == "Investor" and user.profile_id:
        inv = await get_investor_service().get_investor(user.profile_id)
        if inv:
            out["profile"] = {
                "id": inv.get("id"),
                "name": inv.get("name"),
                "firm": inv.get("firm"),
                "thesis_md": inv.get("thesis_md"),
            }
    return out


class ClaimProfilePayload(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    profile_label: str  # "Entrepreneur" | "Investor"
    profile_id: str
    role: str  # must match profile_label


@router.post("/claim", status_code=status.HTTP_201_CREATED)
async def claim_existing_profile(payload: ClaimProfilePayload, request: Request):
    """Migration helper — attach a brand-new :User to an existing
    :Entrepreneur or :Investor that was created before auth landed.

    Gated behind `STUDIO_API_KEY` (admin-only operation; not user-facing).
    """
    if not settings.studio_api_key:
        raise HTTPException(403, "Claim endpoint requires STUDIO_API_KEY to be configured")
    if request.headers.get("X-API-Key") != settings.studio_api_key:
        raise HTTPException(403, "Invalid API key")
    if payload.profile_label not in ("Entrepreneur", "Investor"):
        raise HTTPException(400, f"Invalid profile_label '{payload.profile_label}'")
    if payload.role not in ("entrepreneur", "investor"):
        raise HTTPException(400, f"Invalid role '{payload.role}'")
    if (payload.profile_label == "Entrepreneur" and payload.role != "entrepreneur") or (
        payload.profile_label == "Investor" and payload.role != "investor"
    ):
        raise HTTPException(400, "role must match profile_label")

    try:
        user = await get_auth_service().create_user(
            email=payload.email,
            password=payload.password,
            role=payload.role,
            profile_id=payload.profile_id,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    if user is None:
        raise HTTPException(500, "Failed to create claim user")
    return {"user": user, "claimed": payload.profile_id}


@router.patch("/me/password")
async def change_password(
    payload: ChangePasswordPayload,
    user: CurrentUser = Depends(current_user),
):
    if user.auth_mode != "jwt":
        raise HTTPException(400, "Cannot change password via service auth")
    try:
        ok = await get_auth_service().change_password(
            user.id, payload.old_password, payload.new_password
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(400, "Old password did not match or user missing")
    return {"ok": True}
