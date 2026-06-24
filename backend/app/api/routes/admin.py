"""
Admin REST endpoints — read-everything view.

Read-only in v1: list users / entrepreneurs / investors / BPs / artefacts
across the platform. Moderation actions (suspend, override visibility,
edit-any) are deferred.

All routes require role=admin via `require_role`.
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth_dependencies import CurrentUser, require_role
from app.core.neo4j_db import neo4j_conn

PLATFORM = "bp_agent_studio"

router = APIRouter(prefix="/admin", tags=["Admin"])


def _admin() -> Any:
    """Marker dependency to keep the type checker happy."""
    return Depends(require_role("admin"))


@router.get("/users")
async def list_users(
    user: CurrentUser = Depends(require_role("admin")),
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (u:User)
        OPTIONAL MATCH (u)-[:HAS_PROFILE]->(p)
        RETURN u.id AS id, u.email AS email, u.role AS role,
               toString(u.created_at) AS created_at,
               head(labels(p)) AS profile_label, p.id AS profile_id,
               p.name AS profile_name
        ORDER BY u.created_at DESC
        SKIP $offset LIMIT $limit
        """,
        {"limit": limit, "offset": offset},
    )
    return {"count": len(rows), "users": rows}


@router.get("/entrepreneurs")
async def list_entrepreneurs(
    user: CurrentUser = Depends(require_role("admin")),
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (e:Entrepreneur {platform: $platform})
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan)
        OPTIONAL MATCH (u:User)-[:HAS_PROFILE]->(e)
        WITH e, u, COUNT(DISTINCT bp) AS bp_count,
             COUNT(DISTINCT CASE WHEN bp.visibility = 'public' THEN bp END) AS public_bp_count,
             COUNT(DISTINCT CASE WHEN bp.visibility = 'followship' THEN bp END) AS followship_bp_count
        RETURN e.id AS id, e.name AS name, e.company AS company,
               e.industry AS industry, e.email AS email,
               COALESCE(e.discoverable, true) AS discoverable,
               u.email AS account_email,
               toString(e.created_at) AS created_at,
               bp_count, public_bp_count, followship_bp_count
        ORDER BY e.created_at DESC
        SKIP $offset LIMIT $limit
        """,
        {"platform": PLATFORM, "limit": limit, "offset": offset},
    )
    return {"count": len(rows), "entrepreneurs": rows}


@router.get("/investors")
async def list_investors(
    user: CurrentUser = Depends(require_role("admin")),
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (i:Investor {platform: $platform})
        OPTIONAL MATCH (i)-[r:CAN_VIEW]->(:Entrepreneur)
        OPTIONAL MATCH (u:User)-[:HAS_PROFILE]->(i)
        WITH i, u,
             COUNT(DISTINCT CASE WHEN r.status = 'active' THEN r END) AS active_follows,
             COUNT(DISTINCT CASE WHEN r.status = 'pending' THEN r END) AS pending_follows
        RETURN i.id AS id, i.name AS name, i.firm AS firm, i.email AS email,
               u.email AS account_email,
               toString(i.created_at) AS created_at,
               active_follows, pending_follows
        ORDER BY i.created_at DESC
        SKIP $offset LIMIT $limit
        """,
        {"platform": PLATFORM, "limit": limit, "offset": offset},
    )
    return {"count": len(rows), "investors": rows}


@router.get("/bps")
async def list_bps(
    user: CurrentUser = Depends(require_role("admin")),
    limit: int = 300,
    offset: int = 0,
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (bp:BusinessPlan {platform: $platform})
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN bp.id AS id, bp.title AS title, bp.status AS status,
               COALESCE(bp.visibility, 'private') AS visibility,
               bp.teaser_md AS teaser_md,
               toString(bp.updated_at) AS updated_at,
               toString(bp.created_at) AS created_at,
               e.id AS entrepreneur_id, e.name AS entrepreneur_name,
               e.company AS company
        ORDER BY bp.updated_at DESC
        SKIP $offset LIMIT $limit
        """,
        {"platform": PLATFORM, "limit": limit, "offset": offset},
    )
    return {"count": len(rows), "bps": rows}


@router.get("/artefacts")
async def list_artefacts(
    user: CurrentUser = Depends(require_role("admin")),
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (a:InvestorArtefact {platform: $platform})
        OPTIONAL MATCH (i:Investor)-[:HAS_ARTEFACT]->(a)
        OPTIONAL MATCH (a)-[:DERIVED_FROM]->(bp:BusinessPlan)
        RETURN a.id AS id, a.title AS title, a.template_label AS template_label,
               a.size AS size,
               toString(a.created_at) AS created_at,
               i.id AS investor_id, i.name AS investor_name,
               bp.id AS bp_id, bp.title AS bp_title
        ORDER BY a.created_at DESC
        SKIP $offset LIMIT $limit
        """,
        {"platform": PLATFORM, "limit": limit, "offset": offset},
    )
    return {"count": len(rows), "artefacts": rows}


@router.get("/stats")
async def platform_stats(
    user: CurrentUser = Depends(require_role("admin")),
) -> Dict[str, Any]:
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        OPTIONAL MATCH (u:User)
        WITH COUNT(u) AS user_count
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})
        WITH user_count, COUNT(e) AS entrepreneur_count
        OPTIONAL MATCH (i:Investor {platform: $platform})
        WITH user_count, entrepreneur_count, COUNT(i) AS investor_count
        OPTIONAL MATCH (bp:BusinessPlan {platform: $platform})
        WITH user_count, entrepreneur_count, investor_count,
             COUNT(bp) AS bp_count,
             COUNT(CASE WHEN bp.visibility = 'public' THEN 1 END) AS public_bps,
             COUNT(CASE WHEN bp.visibility = 'followship' THEN 1 END) AS followship_bps,
             COUNT(CASE WHEN COALESCE(bp.visibility, 'private') = 'private' THEN 1 END) AS private_bps
        OPTIONAL MATCH ()-[r:CAN_VIEW]->()
        WITH user_count, entrepreneur_count, investor_count, bp_count,
             public_bps, followship_bps, private_bps,
             COUNT(r) AS follow_edges
        OPTIONAL MATCH (a:InvestorArtefact {platform: $platform})
        RETURN user_count, entrepreneur_count, investor_count, bp_count,
               public_bps, followship_bps, private_bps, follow_edges,
               COUNT(a) AS artefact_count
        """,
        {"platform": PLATFORM},
    )
    return rows[0] if rows else {}
