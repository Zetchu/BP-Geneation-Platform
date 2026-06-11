"""
Tag REST endpoints.

Surfaces:
  GET    /tags/vocabulary                     — closed vocabulary by namespace
  GET    /tags/all                            — all tags + usage counts
  GET    /business-plans/{bp_id}/tags          — tags currently on a BP
  PUT    /business-plans/{bp_id}/tags          — replace tags atomically
  POST   /business-plans/{bp_id}/tags          — add a single tag
  DELETE /business-plans/{bp_id}/tags          — remove a single tag
  POST   /business-plans/{bp_id}/tags/auto     — LLM auto-suggest + write

The auto-suggest endpoint is also useful for backfilling existing BPs
(we run it on each in turn from a one-off script in P5 verification).
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.services.tagging_service import (
    TAG_NAMESPACES,
    VALID_NAMESPACES,
    get_tagging_service,
)
from app.services import embedding_service

router = APIRouter(tags=["Tags"])
embeddings_router = APIRouter(prefix="/embeddings", tags=["Embeddings"])


@router.get("/tags/vocabulary")
async def get_vocabulary():
    """Return the canonical tag vocabulary by namespace."""
    return {"namespaces": TAG_NAMESPACES}


@router.get("/tags/all")
async def list_all_tags():
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    return await svc.list_all_tags()


@router.get("/business-plans/{bp_id}/tags")
async def get_bp_tags(bp_id: str):
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    return {"bp_id": bp_id, "tags": await svc.list_tags_for_bp(bp_id)}


class TagPayload(BaseModel):
    namespace: str
    value: str


class TagsReplace(BaseModel):
    tags: List[TagPayload]


@router.put("/business-plans/{bp_id}/tags")
async def replace_bp_tags(bp_id: str, payload: TagsReplace):
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    for t in payload.tags:
        if t.namespace not in VALID_NAMESPACES:
            raise HTTPException(400, f"Invalid namespace '{t.namespace}'")
    flat = [(t.namespace, t.value) for t in payload.tags]
    final = await svc.set_tags(bp_id, flat)
    return {"bp_id": bp_id, "tags": final}


@router.post("/business-plans/{bp_id}/tags", status_code=status.HTTP_201_CREATED)
async def add_bp_tag(bp_id: str, payload: TagPayload):
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    try:
        ok = await svc.add_tag(bp_id, payload.namespace, payload.value)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(404, "Business plan not found")
    return {"bp_id": bp_id, "added": payload.model_dump()}


@router.delete(
    "/business-plans/{bp_id}/tags",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_bp_tag(bp_id: str, namespace: str, value: str):
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    await svc.remove_tag(bp_id, namespace, value)
    return None


class AutoTagPayload(BaseModel):
    replace_existing: bool = False


@router.post("/business-plans/{bp_id}/tags/auto")
async def auto_tag_bp(bp_id: str, payload: Optional[AutoTagPayload] = None):
    """LLM-driven auto-suggestion. Writes the result to Neo4j.

    Returns the suggested tags (post-write).
    """
    svc = get_tagging_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    replace = payload.replace_existing if payload else False
    suggested = await svc.apply_auto_tags(bp_id, replace_existing=replace)
    if not suggested:
        raise HTTPException(
            422,
            "Auto-tagging returned no suggestions. Either the BP is empty or the LLM call failed.",
        )
    return {"bp_id": bp_id, "suggested": suggested, "replace_existing": replace}


# ─── Embedding admin endpoints ─────────────────────────────────────────


@embeddings_router.post("/backfill")
async def embeddings_backfill():
    """Embed every card on the platform that has content but no embedding.

    Idempotent: cards that already have embeddings are skipped. Long-running
    on first call, fast afterwards.
    """
    n = await embedding_service.backfill_all_cards()
    return {"embedded": n}


@embeddings_router.post("/business-plans/{bp_id}/embed")
async def embed_one_bp(bp_id: str):
    n = await embedding_service.embed_cards_for_bp(bp_id)
    return {"bp_id": bp_id, "embedded": n}


class SearchPayload(BaseModel):
    query: str
    top_k: int = 10
    bp_filter: Optional[List[str]] = None


@embeddings_router.post("/search")
async def search_cards(payload: SearchPayload):
    """Vector search across cards. Pass `bp_filter` to restrict to a list
    of BP ids (the RAG pipeline uses this after tag-filtering)."""
    [vec] = await embedding_service.encode([payload.query])
    rows = await embedding_service.search_cards(
        query_vector=vec,
        top_k=payload.top_k,
        bp_filter=payload.bp_filter,
    )
    return {"query": payload.query, "count": len(rows), "results": rows}
