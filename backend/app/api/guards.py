"""
Resource-level auth guards for API routes.

`current_user` (app.core.auth_dependencies) answers "who is calling?";
these dependencies answer "may they touch THIS resource?". Each one takes
its resource id from the route's path parameter (FastAPI matches by name),
resolves the owning entrepreneur through the visibility service, and
enforces:

  - unauthenticated            → 401 (raised by `current_user`)
  - admin                      → allowed
  - entrepreneur, owns it      → allowed
  - anyone else                → 403 (404 if the resource doesn't exist)

Investor read access to BPs is a different question (visibility tiers) and
stays on the investor routes via `is_visible_to` — these guards protect the
founder-side CRUD surface only.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status

from app.core.auth_dependencies import CurrentUser, current_user
from app.services.visibility_service import get_visibility_service


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this resource",
    )


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


async def require_entrepreneur_access(
    entrepreneur_id: str,
    user: CurrentUser = Depends(current_user),
) -> CurrentUser:
    """Admin, or the entrepreneur themselves."""
    if user.is_admin:
        return user
    if user.is_entrepreneur and user.profile_id == entrepreneur_id:
        return user
    raise _forbidden()


async def require_bp_owner(
    bp_id: str,
    user: CurrentUser = Depends(current_user),
) -> CurrentUser:
    """Admin, or the entrepreneur that owns this business plan."""
    if user.is_admin:
        return user
    owner = await get_visibility_service().get_bp_owner(bp_id)
    if owner is None:
        raise _not_found("Business plan")
    if user.is_entrepreneur and user.profile_id == owner:
        return user
    raise _forbidden()


async def require_card_owner(
    card_id: str,
    user: CurrentUser = Depends(current_user),
) -> CurrentUser:
    """Admin, or the entrepreneur that owns the BP containing this card."""
    if user.is_admin:
        return user
    owner = await get_visibility_service().get_card_owner(card_id)
    if owner is None:
        raise _not_found("Card")
    if user.is_entrepreneur and user.profile_id == owner:
        return user
    raise _forbidden()


async def require_conversation_owner(
    conversation_id: str,
    user: CurrentUser = Depends(current_user),
) -> CurrentUser:
    """Admin, or the entrepreneur that owns this conversation."""
    if user.is_admin:
        return user
    owner = await get_visibility_service().get_conversation_owner(conversation_id)
    if owner is None:
        raise _not_found("Conversation")
    if user.is_entrepreneur and user.profile_id == owner:
        return user
    raise _forbidden()
