"""
Admin agent — REST endpoints for tag governance.

  POST /admin/tag-agent/run         — kick a batch run; admin-only
  GET  /admin/tags/pending          — pending queue
  GET  /admin/tags/master           — approved master vocab + hierarchy
  GET  /admin/tags/decisions        — recent decision log
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth_dependencies import CurrentUser, require_role
from app.core.neo4j_db import neo4j_conn
from app.deepagents.admin_agent import run_admin_agent_once
from app.services.tagging_service import get_tagging_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin · Tags"])

PLATFORM = "bp_agent_studio"


class TagAgentRunPayload(BaseModel):
    max_tags: int = 10


@router.post("/tag-agent/run")
async def run_tag_agent(
    payload: TagAgentRunPayload = TagAgentRunPayload(),
    user: CurrentUser = Depends(require_role("admin")),
):
    """Trigger one batch run of the tag-governance agent."""
    if not get_tagging_service().is_available():
        raise HTTPException(503, "Neo4j unavailable")
    result = await run_admin_agent_once(max_tags=max(1, min(payload.max_tags, 50)))
    return result


@router.get("/tags/pending")
async def list_pending_tags(
    limit: int = 50,
    user: CurrentUser = Depends(require_role("admin")),
):
    rows = await get_tagging_service().list_pending_tags(limit=limit)
    return {"count": len(rows), "tags": rows}


@router.get("/tags/master")
async def list_master_vocab(
    user: CurrentUser = Depends(require_role("admin")),
):
    """Master vocabulary grouped by namespace, with parents + usage counts."""
    return await get_tagging_service().list_master_vocabulary()


@router.get("/tags/decisions")
async def list_recent_decisions(
    limit: int = 50,
    user: CurrentUser = Depends(require_role("admin")),
):
    if not neo4j_conn.is_connected():
        raise HTTPException(503, "Neo4j unavailable")
    rows = await neo4j_conn.execute_query(
        """
        MATCH (d:TagDecision)-[:ON_TAG]->(t:Tag)
        OPTIONAL MATCH (d)-[:TARGET]->(target:Tag)
        RETURN d.id AS id, d.action AS action, d.reasoning AS reasoning,
               d.decided_by AS decided_by, toString(d.ts) AS ts,
               t.id AS tag_id, t.namespace AS namespace, t.value AS value,
               target.id AS target_id, target.value AS target_value
        ORDER BY d.ts DESC
        LIMIT $limit
        """,
        {"limit": limit},
    )
    return {"count": len(rows), "decisions": rows}
