"""
Investor REST endpoints.

Investor CRUD + BP visibility selector. Follow flow lives in P2 (added
incrementally as the next slice).

Trust model: every identity-scoped route is guarded by a JWT dependency —
`require_investor_access` / `require_entrepreneur_access` bind the path id to
the logged-in user's profile (admins bypass). Service-auth headers remain
usable for dev scripts while ENABLE_SERVICE_AUTH is on; set STUDIO_API_KEY (or
disable service auth) in production or the header fallback is unkeyed.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.agents.neo4j_agent import get_neo4j_agent
from app.core.auth_dependencies import (
    CurrentUser,
    current_user,
    require_entrepreneur_access,
    require_investor_access,
    require_role,
)
from app.services.follow_service import get_follow_service
from app.services.investor_service import (
    get_investor_service,
    get_saved_search_service,
)
from app.services.rag_service import get_rag_service
from app.services.transform_service import get_transform_service
from app.services.visibility_service import (
    VALID_VISIBILITY_VALUES,
    get_visibility_service,
)

router = APIRouter(prefix="/investors", tags=["Investors"])
visibility_router = APIRouter(prefix="/business-plans", tags=["BP Visibility"])
follow_router = APIRouter(tags=["Followship"])
templates_router = APIRouter(prefix="/investor-templates", tags=["Investor Templates"])


# ─── Templates list (separate prefix to avoid /investors/{id} collision) ─


@templates_router.get("")
async def list_templates(user: CurrentUser = Depends(current_user)):
    """Return the list of available transform templates."""
    return {"templates": await get_transform_service().list_templates()}


# ─── Investor profile CRUD ────────────────────────────────────────────


class InvestorCreate(BaseModel):
    name: str = Field(..., min_length=1)
    email: Optional[str] = None
    firm: Optional[str] = None
    thesis_md: Optional[str] = None


class InvestorUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    firm: Optional[str] = None
    thesis_md: Optional[str] = None


@router.get("")
async def list_investors(user: CurrentUser = Depends(require_role("admin"))):
    svc = get_investor_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    return {"investors": await svc.list_investors()}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_investor(
    payload: InvestorCreate, user: CurrentUser = Depends(require_role("admin"))
):
    svc = get_investor_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    investor = await svc.create_investor(
        name=payload.name,
        email=payload.email,
        firm=payload.firm,
        thesis_md=payload.thesis_md,
    )
    if investor is None:
        raise HTTPException(500, "Failed to create investor")
    return investor


@router.get("/{investor_id}")
async def get_investor(
    investor_id: str, user: CurrentUser = Depends(require_investor_access)
):
    svc = get_investor_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    investor = await svc.get_investor(investor_id)
    if investor is None:
        raise HTTPException(404, "Investor not found")
    return investor


@router.patch("/{investor_id}")
async def update_investor(
    investor_id: str,
    payload: InvestorUpdate,
    user: CurrentUser = Depends(require_investor_access),
):
    svc = get_investor_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    updated = await svc.update_investor(
        investor_id, **payload.model_dump(exclude_unset=True)
    )
    if updated is None:
        raise HTTPException(404, "Investor not found")
    return updated


@router.delete("/{investor_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_investor(
    investor_id: str, user: CurrentUser = Depends(require_role("admin"))
):
    svc = get_investor_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    ok = await svc.delete_investor(investor_id)
    if not ok:
        raise HTTPException(404, "Investor not found")
    return None


# ─── Investor's visible BP feed ───────────────────────────────────────


@router.get("/{investor_id}/visible-bps")
async def list_visible_bps(
    investor_id: str,
    limit: int = 50,
    offset: int = 0,
    user: CurrentUser = Depends(require_investor_access),
):
    """Return BPs the investor currently has read access to.

    Encodes the access rule via `visibility_service.visible_bps_for`.
    """
    vsvc = get_visibility_service()
    if not vsvc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    bps = await vsvc.visible_bps_for(investor_id, limit=limit, offset=offset)
    return {"investor_id": investor_id, "count": len(bps), "bps": bps}


class RAGSearchPayload(BaseModel):
    query: str
    top_k: int = 10


@router.post("/{investor_id}/search")
async def investor_rag_search(
    investor_id: str,
    payload: RAGSearchPayload,
    user: CurrentUser = Depends(require_investor_access),
):
    """Hybrid tag-filter + embedding-rerank search over the investor's
    visible BP universe. Used by the investor workspace search bar."""
    svc = get_rag_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    result = await svc.search(
        investor_id=investor_id,
        query=payload.query,
        top_k=payload.top_k,
    )
    return result


@router.get("/{investor_id}/bps/{bp_id}")
async def get_visible_bp(
    investor_id: str,
    bp_id: str,
    user: CurrentUser = Depends(require_investor_access),
):
    """Read-only BP structure for investors. Visibility-gated.

    Returns 403 if the BP exists but is not visible to this investor,
    so the frontend can distinguish "no such BP" from "no access yet".
    """
    vsvc = get_visibility_service()
    if not vsvc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    visible = await vsvc.is_visible_to(bp_id, investor_id)
    if not visible:
        tier = await vsvc.get_bp_visibility(bp_id)
        # `private` is treated as not existing for the investor — no info leak.
        if tier is None or tier == "private":
            raise HTTPException(404, "Business plan not found")
        # `followship` exists but the investor lacks an active follow — give
        # them an actionable hint.
        raise HTTPException(
            403,
            "This business plan is followship-tier. "
            "Request a follow with the entrepreneur to gain access.",
        )
    structure = await get_neo4j_agent().get_bp_structure(bp_id)
    if not structure:
        raise HTTPException(404, "Business plan not found")
    return structure


# ─── BP visibility tier (entrepreneur-side action) ────────────────────


class VisibilityUpdate(BaseModel):
    tier: str = Field(..., description="One of: private, followship, public")


async def _require_bp_ownership(bp_id: str, user: CurrentUser) -> None:
    """403 unless the logged-in entrepreneur owns the BP (admins bypass)."""
    if user.is_admin:
        return
    from app.core.neo4j_db import neo4j_conn

    rows = await neo4j_conn.execute_query(
        """
        MATCH (e:Entrepreneur {id: $eid, platform: 'bp_agent_studio'})
              -[:HAS_BP]->(bp:BusinessPlan {id: $bp_id})
        RETURN bp.id AS id
        """,
        {"eid": user.profile_id, "bp_id": bp_id},
    )
    if not rows:
        raise HTTPException(403, "You do not own this business plan")


@visibility_router.patch("/{bp_id}/visibility")
async def set_bp_visibility(
    bp_id: str,
    payload: VisibilityUpdate,
    user: CurrentUser = Depends(require_role("entrepreneur", "admin")),
):
    if payload.tier not in VALID_VISIBILITY_VALUES:
        raise HTTPException(
            400,
            f"Invalid tier '{payload.tier}'. Must be one of "
            f"{sorted(VALID_VISIBILITY_VALUES)}.",
        )
    await _require_bp_ownership(bp_id, user)
    vsvc = get_visibility_service()
    if not vsvc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    updated = await vsvc.set_bp_visibility(bp_id, payload.tier)
    if updated is None:
        raise HTTPException(404, "Business plan not found")
    return updated


@visibility_router.get("/{bp_id}/visibility")
async def get_bp_visibility(bp_id: str, user: CurrentUser = Depends(current_user)):
    vsvc = get_visibility_service()
    if not vsvc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    tier = await vsvc.get_bp_visibility(bp_id)
    if tier is None:
        raise HTTPException(404, "Business plan not found")
    return {"bp_id": bp_id, "visibility": tier}


# ─── Follow flow ──────────────────────────────────────────────────────
#
# Two paths to grant access:
#
#   A) Investor → Entrepreneur:
#        POST /investors/{investor_id}/follows/{entrepreneur_id}   (request)
#        POST /entrepreneurs/{entrepreneur_id}/follow-requests/{investor_id}/accept
#        POST /entrepreneurs/{entrepreneur_id}/follow-requests/{investor_id}/deny
#
#   B) Entrepreneur → Investor (auto-active):
#        POST /entrepreneurs/{entrepreneur_id}/invitations/{investor_id}
#
# Reads:
#   GET /entrepreneurs/{entrepreneur_id}/follow-requests      (pending, for the panel)
#   GET /entrepreneurs/{entrepreneur_id}/active-followers     (active, for "who has access")
#   GET /investors/{investor_id}/follows?status=...           (investor's own perspective)
#
# Revoke (entrepreneur cuts active access):
#   POST /entrepreneurs/{entrepreneur_id}/active-followers/{investor_id}/revoke


class FollowMessage(BaseModel):
    message: Optional[str] = None


def _ensure_follow_service():
    svc = get_follow_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    return svc


# A) investor-initiated request
@follow_router.post("/investors/{investor_id}/follows/{entrepreneur_id}")
async def request_follow(
    investor_id: str,
    entrepreneur_id: str,
    payload: Optional[FollowMessage] = None,
    user: CurrentUser = Depends(require_investor_access),
):
    svc = _ensure_follow_service()
    rec = await svc.request_follow(
        investor_id=investor_id,
        entrepreneur_id=entrepreneur_id,
        message=payload.message if payload else None,
    )
    if rec is None:
        raise HTTPException(404, "Investor or entrepreneur not found")
    return rec


# entrepreneur accepts
@follow_router.post(
    "/entrepreneurs/{entrepreneur_id}/follow-requests/{investor_id}/accept"
)
async def accept_follow(
    entrepreneur_id: str,
    investor_id: str,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rec = await svc.accept_follow(entrepreneur_id, investor_id)
    if rec is None:
        raise HTTPException(404, "Follow edge not found")
    return rec


# entrepreneur denies
@follow_router.post(
    "/entrepreneurs/{entrepreneur_id}/follow-requests/{investor_id}/deny"
)
async def deny_follow(
    entrepreneur_id: str,
    investor_id: str,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rec = await svc.deny_follow(entrepreneur_id, investor_id)
    if rec is None:
        raise HTTPException(404, "Follow edge not found")
    return rec


# entrepreneur revokes a previously active follow
@follow_router.post(
    "/entrepreneurs/{entrepreneur_id}/active-followers/{investor_id}/revoke"
)
async def revoke_follow(
    entrepreneur_id: str,
    investor_id: str,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rec = await svc.revoke_follow(entrepreneur_id, investor_id)
    if rec is None:
        raise HTTPException(404, "Follow edge not found")
    return rec


# B) entrepreneur-initiated invite (auto-active)
@follow_router.post("/entrepreneurs/{entrepreneur_id}/invitations/{investor_id}")
async def invite_investor(
    entrepreneur_id: str,
    investor_id: str,
    payload: Optional[FollowMessage] = None,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rec = await svc.invite_investor(
        entrepreneur_id=entrepreneur_id,
        investor_id=investor_id,
        message=payload.message if payload else None,
    )
    if rec is None:
        raise HTTPException(404, "Investor or entrepreneur not found")
    return rec


# pending requests (entrepreneur side — feeds FollowRequestPanel)
@follow_router.get("/entrepreneurs/{entrepreneur_id}/follow-requests")
async def list_pending_follow_requests(
    entrepreneur_id: str,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rows = await svc.list_pending_for_entrepreneur(entrepreneur_id)
    return {"entrepreneur_id": entrepreneur_id, "count": len(rows), "requests": rows}


# active followers (entrepreneur side — "who has access")
@follow_router.get("/entrepreneurs/{entrepreneur_id}/active-followers")
async def list_active_followers(
    entrepreneur_id: str,
    user: CurrentUser = Depends(require_entrepreneur_access),
):
    svc = _ensure_follow_service()
    rows = await svc.list_active_for_entrepreneur(entrepreneur_id)
    return {"entrepreneur_id": entrepreneur_id, "count": len(rows), "followers": rows}


# ─── Transform / artefacts ────────────────────────────────────────────
#
# NOTE: GET /investors/templates would clash with /investors/{investor_id};
# route to /investor-templates (no path param) to avoid the conflict.


class TransformPayload(BaseModel):
    """Two paths to transform a BP — exactly one must be set:

    - `template_id` for a built-in template ('memo' or 'scorecard'),
      using the deterministic shipped renderers.
    - `doc_ids` (file ids from this investor's storage) for a custom
      transform. Files classified `kind=template` are filled; files with
      `kind=methodology` are passed as guidance. Output saved as artefact.

    `instructions` is optional freeform text the LLM applies when mapping.
    """

    template_id: Optional[str] = None
    doc_ids: Optional[List[str]] = None
    instructions: Optional[str] = None


@router.post("/{investor_id}/bps/{bp_id}/transform", status_code=status.HTTP_201_CREATED)
async def transform_bp(
    investor_id: str,
    bp_id: str,
    payload: TransformPayload,
    user: CurrentUser = Depends(require_investor_access),
):
    if not payload.template_id and not payload.doc_ids:
        raise HTTPException(400, "Provide either template_id or doc_ids.")

    # Path A: built-in template
    if payload.template_id:
        svc = get_transform_service()
        if not svc.is_available():
            raise HTTPException(503, "Neo4j unavailable")
        try:
            rec = await svc.transform(
                investor_id=investor_id,
                bp_id=bp_id,
                template_id=payload.template_id,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
        if rec is None:
            raise HTTPException(
                403,
                "BP not visible to this investor — request a follow first.",
            )
        return rec

    # Path B: custom storage-based transform
    from app.services.investor_storage_service import (
        get_investor_storage_service,
    )
    from app.skills.bp_to_custom_template_skill import (
        transform_bp_to_template,
    )

    storage = get_investor_storage_service()
    template_doc_id: Optional[str] = None
    methodology_ids: List[str] = []
    for did in payload.doc_ids or []:
        meta = await storage.get_file(investor_id, did)
        if not meta:
            raise HTTPException(404, f"Doc {did} not found in storage.")
        if meta.get("kind") == "template" and template_doc_id is None:
            template_doc_id = did
        elif meta.get("kind") == "methodology":
            methodology_ids.append(did)
    if not template_doc_id:
        raise HTTPException(
            400,
            "At least one of the selected docs must be classified as kind='template'.",
        )

    try:
        result = await transform_bp_to_template(
            investor_id=investor_id,
            bp_id=bp_id,
            template_file_id=template_doc_id,
            methodology_file_ids=methodology_ids,
            instructions=payload.instructions or "",
        )
    except PermissionError:
        raise HTTPException(
            403, "BP not visible to this investor — request a follow first."
        )
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Transform failed: {e}")
    return result


@router.get("/{investor_id}/artefacts")
async def list_artefacts(
    investor_id: str, user: CurrentUser = Depends(require_investor_access)
):
    rows = await get_transform_service().list_artefacts(investor_id)
    return {"investor_id": investor_id, "count": len(rows), "artefacts": rows}


@router.get("/{investor_id}/artefacts/{artefact_id}/download")
async def download_artefact(
    investor_id: str,
    artefact_id: str,
    user: CurrentUser = Depends(require_investor_access),
):
    svc = get_transform_service()
    meta = await svc.get_artefact(investor_id, artefact_id)
    if not meta:
        raise HTTPException(404, "Artefact not found")
    path = svc.artefact_path(meta["filename"])
    if not path.exists():
        raise HTTPException(404, "Artefact file missing on disk")
    return FileResponse(
        path=str(path),
        filename=meta["filename"],
        media_type=meta.get("mime") or "application/octet-stream",
    )


@router.delete(
    "/{investor_id}/artefacts/{artefact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_artefact(
    investor_id: str,
    artefact_id: str,
    user: CurrentUser = Depends(require_investor_access),
):
    ok = await get_transform_service().delete_artefact(investor_id, artefact_id)
    if not ok:
        raise HTTPException(404, "Artefact not found")
    return None


# ─── Saved searches ───────────────────────────────────────────────────


class SavedSearchPayload(BaseModel):
    name: str
    query: str


@router.get("/{investor_id}/saved-searches")
async def list_saved_searches(
    investor_id: str, user: CurrentUser = Depends(require_investor_access)
):
    rows = await get_saved_search_service().list(investor_id)
    return {"investor_id": investor_id, "count": len(rows), "saved": rows}


@router.post(
    "/{investor_id}/saved-searches", status_code=status.HTTP_201_CREATED
)
async def create_saved_search(
    investor_id: str,
    payload: SavedSearchPayload,
    user: CurrentUser = Depends(require_investor_access),
):
    if not payload.name.strip() or not payload.query.strip():
        raise HTTPException(400, "name and query must be non-empty")
    rec = await get_saved_search_service().create(
        investor_id=investor_id,
        name=payload.name.strip(),
        query=payload.query.strip(),
    )
    if rec is None:
        raise HTTPException(404, "Investor not found")
    return rec


@router.delete(
    "/{investor_id}/saved-searches/{search_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_saved_search(
    investor_id: str,
    search_id: str,
    user: CurrentUser = Depends(require_investor_access),
):
    ok = await get_saved_search_service().delete(investor_id, search_id)
    if not ok:
        raise HTTPException(404, "Saved search not found")
    return None


# investor's perspective on their follows
@follow_router.get("/investors/{investor_id}/follows")
async def list_follows_for_investor(
    investor_id: str,
    status: Optional[str] = None,
    user: CurrentUser = Depends(require_investor_access),
):
    svc = _ensure_follow_service()
    try:
        rows = await svc.list_follows_for_investor(investor_id, status=status)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"investor_id": investor_id, "count": len(rows), "follows": rows}
