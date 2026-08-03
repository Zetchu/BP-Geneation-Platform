"""
Entrepreneurs API endpoints.

Handles entrepreneur and business plan CRUD operations.
All writes go through Neo4jAgent for validation, lineage tracking, and event publishing.
Reads use Neo4jAgent directly (same read methods).
"""

from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.agents.neo4j_agent import neo4j_agent
from app.api.guards import (
    require_bp_owner,
    require_card_owner,
    require_entrepreneur_access,
)
from app.core.auth_dependencies import (
    CurrentUser,
    current_user,
    require_role,
)
from app.services.entrepreneur_service import entrepreneur_service

router = APIRouter(prefix="/entrepreneurs", tags=["Entrepreneurs"])


# Request/Response Models
class EntrepreneurCreate(BaseModel):
    name: str
    company: Optional[str] = None
    email: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None


class EntrepreneurUpdate(BaseModel):
    name: Optional[str] = None
    company: Optional[str] = None
    email: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None
    discoverable: Optional[bool] = None


class BusinessPlanCreate(BaseModel):
    title: str


class BusinessPlanUpdate(BaseModel):
    title: Optional[str] = None
    teaser_md: Optional[str] = None


class CardCreate(BaseModel):
    title: str
    content: str


class CardUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None


# ─── Browse + public profile (Phase 5) ──────────────────────────────
# Registered BEFORE /{entrepreneur_id} to avoid path-param collision.


@router.get("/discover")
async def discover_entrepreneurs(
    user: CurrentUser = Depends(require_role("investor", "admin")),
    limit: int = 50,
    offset: int = 0,
):
    """List discoverable entrepreneurs — investor/admin only.

    For investors, the response includes follow_status against each
    entrepreneur (active / pending / denied / null).
    """
    rows = await entrepreneur_service.list_discoverable(
        viewer_investor_id=(user.profile_id if user.is_investor else None),
        limit=limit,
        offset=offset,
    )
    return {"count": len(rows), "entrepreneurs": rows}


@router.get("/{entrepreneur_id}/profile")
async def get_public_entrepreneur_profile(
    entrepreneur_id: str,
    user: CurrentUser = Depends(require_role("investor", "admin")),
):
    """Public-to-investors view of an entrepreneur. BPs are listed with
    visibility-aware previews (teaser/tags) and a `can_open` flag.

    Hides private BPs from non-admin viewers entirely.
    """
    profile = await entrepreneur_service.get_public_profile(
        entrepreneur_id,
        viewer_investor_id=(user.profile_id if user.is_investor else None),
        viewer_role=user.role,
    )
    if not profile:
        raise HTTPException(404, "Entrepreneur not found")
    if not profile.get("discoverable") and not user.is_admin:
        # Investor with an active follow can still see, but otherwise hidden
        if profile.get("follow_status") != "active":
            raise HTTPException(404, "Entrepreneur not found")
    return profile


# Entrepreneur Endpoints
@router.get("/", dependencies=[Depends(require_role("admin"))])
async def list_entrepreneurs():
    """Get all entrepreneurs — admin only."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    entrepreneurs = await neo4j_agent.get_all_entrepreneurs()
    return {"entrepreneurs": entrepreneurs}


@router.post("/", dependencies=[Depends(require_role("admin"))])
async def create_entrepreneur(data: EntrepreneurCreate):
    """Create a new entrepreneur — admin only (signup creates profiles via /auth)."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.create_entrepreneur(
        name=data.name,
        company=data.company,
        email=data.email,
        industry=data.industry,
        description=data.description,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return result.data


@router.get("/{entrepreneur_id}", dependencies=[Depends(require_entrepreneur_access)])
async def get_entrepreneur(entrepreneur_id: str):
    """Get an entrepreneur by ID with their business plans."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    entrepreneur = await neo4j_agent.get_entrepreneur(entrepreneur_id)

    if not entrepreneur:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Entrepreneur not found",
        )

    return entrepreneur


@router.patch("/{entrepreneur_id}", dependencies=[Depends(require_entrepreneur_access)])
async def update_entrepreneur(entrepreneur_id: str, data: EntrepreneurUpdate):
    """Update an entrepreneur's details."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    update_data = data.model_dump(exclude_unset=True)
    result = await neo4j_agent.update_entrepreneur(entrepreneur_id, **update_data)

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.message,
        )

    return {"success": True}


@router.delete("/{entrepreneur_id}", dependencies=[Depends(require_entrepreneur_access)])
async def delete_entrepreneur(entrepreneur_id: str):
    """Delete an entrepreneur and cascade-delete all their business plans, conversations, and data rooms."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.delete_entrepreneur(entrepreneur_id)

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    # Invalidate any cached agents for this entrepreneur
    try:
        from app.api.routes.copilot import _agent_cache
        stale = [k for k in _agent_cache if k.startswith(f"{entrepreneur_id}:")]
        for k in stale:
            del _agent_cache[k]
    except Exception:
        pass

    return {"success": True}


# Business Plan Endpoints
@router.post("/{entrepreneur_id}/business-plans", dependencies=[Depends(require_entrepreneur_access)])
async def create_business_plan(entrepreneur_id: str, data: BusinessPlanCreate):
    """Create a new business plan for an entrepreneur."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    # Verify entrepreneur exists
    entrepreneur = await neo4j_agent.get_entrepreneur(entrepreneur_id)
    if not entrepreneur:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Entrepreneur not found",
        )

    result = await neo4j_agent.create_business_plan(
        entrepreneur_id=entrepreneur_id,
        title=data.title,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return result.data


# ─── Agent-change review ──────────────────────────────────────────────
# Agent writes commit immediately (the agent reads cards back mid-turn), so
# review is "apply, then accept or undo" rather than staged approval. See
# app/services/card_review_service.py.


@router.get(
    "/{entrepreneur_id}/business-plans/{bp_id}/pending-changes",
    dependencies=[Depends(require_bp_owner)],
)
async def list_pending_changes(entrepreneur_id: str, bp_id: str):
    """Cards the agent touched that the user hasn't accepted or undone yet,
    each with the pre-change content so the UI can render a diff."""
    from app.services.card_review_service import get_card_review_service

    changes = await get_card_review_service().list_pending(bp_id)
    return {"count": len(changes), "changes": changes}


@router.post(
    "/cards/{card_id}/review/accept", dependencies=[Depends(require_card_owner)]
)
async def accept_card_change(card_id: str):
    """Keep the agent's change and clear the review flag."""
    from app.services.card_review_service import get_card_review_service

    ok = await get_card_review_service().accept(card_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"status": "accepted", "card_id": card_id}


@router.post(
    "/cards/{card_id}/review/undo", dependencies=[Depends(require_card_owner)]
)
async def undo_card_change(card_id: str):
    """Revert the agent's change — restores the snapshot, or deletes the card
    when the agent created it."""
    from app.services.card_review_service import get_card_review_service

    result = await get_card_review_service().undo(card_id)
    if result.get("action") == "noop" and not result.get("bp_id"):
        raise HTTPException(status_code=404, detail="Card not found")
    return {"status": "undone", "card_id": card_id, **result}


@router.post(
    "/{entrepreneur_id}/business-plans/{bp_id}/review/accept-all",
    dependencies=[Depends(require_bp_owner)],
)
async def accept_all_changes(entrepreneur_id: str, bp_id: str):
    from app.services.card_review_service import get_card_review_service

    n = await get_card_review_service().accept_all(bp_id)
    return {"status": "accepted", "count": n}


@router.post(
    "/{entrepreneur_id}/business-plans/{bp_id}/review/undo-all",
    dependencies=[Depends(require_bp_owner)],
)
async def undo_all_changes(entrepreneur_id: str, bp_id: str):
    from app.services.card_review_service import get_card_review_service

    n = await get_card_review_service().undo_all(bp_id)
    return {"status": "undone", "count": n}


@router.get("/{entrepreneur_id}/business-plans/{bp_id}", dependencies=[Depends(require_bp_owner)])
async def get_business_plan_structure(entrepreneur_id: str, bp_id: str):
    """Get the full structure of a business plan."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    bp_structure = await neo4j_agent.get_bp_structure(bp_id)

    if not bp_structure:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business plan not found",
        )

    return bp_structure


@router.get(
    "/{entrepreneur_id}/business-plans/{bp_id}/readiness",
    dependencies=[Depends(require_bp_owner)],
)
async def get_business_plan_readiness(entrepreneur_id: str, bp_id: str):
    """Investor-readiness report for a business plan.

    Returns an overall 0-100 score, per-section status (missing/thin/solid), a
    'what's missing' checklist, and any financial inconsistencies. Powers the
    readiness meter in the workspace so the entrepreneur always knows what to
    work on next.
    """
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    bp_structure = await neo4j_agent.get_bp_structure(bp_id)
    if not bp_structure:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business plan not found",
        )

    from app.services.readiness_service import get_readiness_service

    # Reuse the structure fetched for the 404 check — avoids re-reading every
    # card's content a second time per request.
    return await get_readiness_service().compute_readiness(bp_id, bp=bp_structure)


@router.post("/{entrepreneur_id}/business-plans/{bp_id}/duplicate", dependencies=[Depends(require_bp_owner)])
async def duplicate_business_plan(entrepreneur_id: str, bp_id: str):
    """Duplicate a business plan (tabs + cards only)."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.duplicate_business_plan(
        entrepreneur_id=entrepreneur_id,
        source_bp_id=bp_id,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return result.data


@router.patch("/{entrepreneur_id}/business-plans/{bp_id}", dependencies=[Depends(require_bp_owner)])
async def update_business_plan(entrepreneur_id: str, bp_id: str, data: BusinessPlanUpdate):
    """Update a business plan's title."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    update_data = data.model_dump(exclude_unset=True)
    result = await neo4j_agent.update_business_plan(bp_id, **update_data)

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.message,
        )

    return {"success": True}


@router.delete("/{entrepreneur_id}/business-plans/{bp_id}", dependencies=[Depends(require_bp_owner)])
async def delete_business_plan(entrepreneur_id: str, bp_id: str):
    """Delete a business plan."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.delete_business_plan(bp_id)

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    # Invalidate the cached agent for this BP so a new one rebuilds next turn
    try:
        from app.api.routes.copilot import _agent_cache
        cache_key = f"{entrepreneur_id}:{bp_id}"
        if cache_key in _agent_cache:
            del _agent_cache[cache_key]
    except Exception:
        pass

    return {"success": True}


# Card Endpoints
@router.post("/{entrepreneur_id}/business-plans/{bp_id}/tabs/{tab_slug}/cards", dependencies=[Depends(require_bp_owner)])
async def add_card(entrepreneur_id: str, bp_id: str, tab_slug: str, data: CardCreate):
    """Add a new card to a tab."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.add_card_to_tab(
        bp_id=bp_id,
        tab_slug=tab_slug,
        title=data.title,
        content=data.content,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return {"card_id": result.entity_id}


@router.patch("/cards/{card_id}", dependencies=[Depends(require_card_owner)])
async def update_card(card_id: str, data: CardUpdate):
    """Update a card's content."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.update_card(
        card_id=card_id,
        content=data.content,
        title=data.title,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.message,
        )

    return {"success": True}


@router.delete("/cards/{card_id}", dependencies=[Depends(require_card_owner)])
async def delete_card(card_id: str):
    """Delete a card."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.delete_card(card_id)

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return {"success": True}


@router.get("/cards/{card_id}/versions", dependencies=[Depends(require_card_owner)])
async def list_card_versions(card_id: str):
    """List previous versions of a card (newest first, up to 50)."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    versions = await neo4j_agent.list_card_versions(card_id)
    return {"versions": versions}


@router.post("/cards/{card_id}/versions/{version_id}/restore", dependencies=[Depends(require_card_owner)])
async def restore_card_version(card_id: str, version_id: str):
    """Restore a card to a previous version. The current state is snapshotted first."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    result = await neo4j_agent.restore_card_version(card_id, version_id)
    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=result.message
        )
    return {"success": True}
