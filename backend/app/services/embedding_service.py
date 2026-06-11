"""
Embedding Service — sentence-transformer encodings for `:Card` content.

Why per card and not per BP?
  Card content is the natural retrieval unit (Exec Summary card, Risk
  Factors card, etc.). Per-card embeddings let RAG cite the specific
  section that matched.

Why all-MiniLM-L6-v2?
  Local, CPU-friendly, 384-dim, ~22MB model footprint. Good enough for
  narrative similarity at platform scale (hundreds → low thousands of BPs).
  Trade-off explicit: this is below SOTA but cheap, fast, and avoids a
  network round-trip for every card change.

Index: Neo4j 5.13+ native vector index on `Card.embedding`. Created at
startup (idempotent).

Triggers:
  - Backfill: explicit one-shot call (admin endpoint or script).
  - Live: subscriber on `neo4j_agent`'s DataChange events for cards
    debounces (~5s) and re-embeds touched cards.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

# Model identifier for HuggingFace. all-MiniLM-L6-v2 is 384-dim.
EMBED_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBED_DIM = 384
VECTOR_INDEX_NAME = "card_embedding_idx"

# Lazy global model — loaded once on first use to avoid blocking startup.
_model_lock = threading.Lock()
_model = None  # type: Optional[Any]


def _get_model():
    """Lazy-load the sentence-transformer model. Thread-safe."""
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is None:
            try:
                from sentence_transformers import SentenceTransformer

                logger.info(f"Loading embedding model: {EMBED_MODEL_NAME}")
                _model = SentenceTransformer(EMBED_MODEL_NAME)
                logger.info("Embedding model loaded.")
            except Exception as e:
                logger.error(f"Failed to load embedding model: {e}")
                _model = None
        return _model


def _encode_sync(texts: List[str]) -> List[List[float]]:
    """Encode a batch synchronously. Caller wraps in run_in_executor for
    async paths."""
    model = _get_model()
    if model is None:
        return [[0.0] * EMBED_DIM for _ in texts]
    if not texts:
        return []
    vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [list(map(float, v)) for v in vectors]


async def encode(texts: List[str]) -> List[List[float]]:
    """Encode a batch of texts → 384-dim normalised vectors."""
    if not texts:
        return []
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _encode_sync, texts)


# ─── Index management ──────────────────────────────────────────────────


async def ensure_vector_index() -> None:
    """Create the Neo4j vector index for Card.embedding if missing.

    Cosine similarity is the right metric for sentence-transformer outputs
    when normalised (which we do via `normalize_embeddings=True`).
    """
    if not neo4j_conn.is_connected():
        return
    query = f"""
    CREATE VECTOR INDEX {VECTOR_INDEX_NAME} IF NOT EXISTS
    FOR (c:Card) ON (c.embedding)
    OPTIONS {{
        indexConfig: {{
            `vector.dimensions`: {EMBED_DIM},
            `vector.similarity_function`: 'cosine'
        }}
    }}
    """
    try:
        await neo4j_conn.execute_query(query, {})
        logger.info(f"Vector index '{VECTOR_INDEX_NAME}' ensured.")
    except Exception as e:
        logger.error(f"Failed to ensure vector index: {e}")


# ─── Per-card embedding ops ────────────────────────────────────────────


async def embed_card(card_id: str) -> bool:
    """Re-embed a single card by id. Returns True if written."""
    if not neo4j_conn.is_connected():
        return False
    rows = await neo4j_conn.execute_query(
        """
        MATCH (c:Card {id: $card_id})
        RETURN c.id AS id, c.title AS title, c.content_md AS content_md
        """,
        {"card_id": card_id},
    )
    if not rows:
        return False
    card = rows[0]
    text = _card_text(card)
    if not text:
        return False
    [vec] = await encode([text])
    await neo4j_conn.execute_query(
        """
        MATCH (c:Card {id: $card_id})
        CALL db.create.setNodeVectorProperty(c, 'embedding', $vec)
        SET c.embedded_at = datetime()
        RETURN c.id AS id
        """,
        {"card_id": card_id, "vec": vec},
    )
    return True


async def embed_cards_for_bp(bp_id: str) -> int:
    """Embed every card under a BP. Returns count of cards embedded."""
    if not neo4j_conn.is_connected():
        return 0
    rows = await neo4j_conn.execute_query(
        """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
              -[:HAS_TAB]->(:Tab)-[:HAS_CARD]->(c:Card)
        RETURN c.id AS id, c.title AS title, c.content_md AS content_md
        """,
        {"bp_id": bp_id, "platform": PLATFORM},
    )
    return await _embed_rows(rows)


async def backfill_all_cards(batch_size: int = 32) -> int:
    """One-shot: embed every card on the platform that has content but no
    embedding yet. Returns count embedded."""
    if not neo4j_conn.is_connected():
        return 0
    rows = await neo4j_conn.execute_query(
        """
        MATCH (bp:BusinessPlan {platform: $platform})
              -[:HAS_TAB]->(:Tab)-[:HAS_CARD]->(c:Card)
        WHERE c.content_md IS NOT NULL AND c.content_md <> ''
              AND c.embedding IS NULL
        RETURN c.id AS id, c.title AS title, c.content_md AS content_md
        """,
        {"platform": PLATFORM},
    )
    return await _embed_rows(rows, batch_size=batch_size)


async def _embed_rows(rows: List[Dict[str, Any]], batch_size: int = 32) -> int:
    """Embed a list of card rows in batches."""
    if not rows:
        return 0
    total = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        texts = [_card_text(r) for r in batch]
        # Skip empty payloads but keep alignment
        non_empty_idx = [j for j, t in enumerate(texts) if t]
        if not non_empty_idx:
            continue
        vectors = await encode([texts[j] for j in non_empty_idx])
        for k, j in enumerate(non_empty_idx):
            card = batch[j]
            await neo4j_conn.execute_query(
                """
                MATCH (c:Card {id: $card_id})
                CALL db.create.setNodeVectorProperty(c, 'embedding', $vec)
                SET c.embedded_at = datetime()
                RETURN c.id AS id
                """,
                {"card_id": card["id"], "vec": vectors[k]},
            )
            total += 1
        logger.info(f"Embedded batch {i // batch_size + 1}: {total}/{len(rows)}")
    return total


# ─── Vector search (used by RAG in P7) ─────────────────────────────────


async def search_cards(
    query_vector: List[float],
    top_k: int = 25,
    bp_filter: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Vector-search the card index. Optionally restrict to a BP id list.

    Returns rows with bp_id, card_id, score, title, content_md, tab_name.
    """
    if not neo4j_conn.is_connected():
        return []
    if bp_filter:
        # Fetch a wider top-K then filter (Neo4j doesn't support pre-filter
        # on vector index queries before 5.18). Cheap when filter is small.
        wider_k = max(top_k * 4, top_k + 50)
        query = f"""
        CALL db.index.vector.queryNodes('{VECTOR_INDEX_NAME}', $k, $vec)
        YIELD node AS c, score
        MATCH (bp:BusinessPlan)-[:HAS_TAB]->(tab:Tab)-[:HAS_CARD]->(c)
        WHERE bp.id IN $bp_filter
        RETURN bp.id AS bp_id, c.id AS card_id, c.title AS title,
               c.content_md AS content_md, tab.name AS tab_name, score
        ORDER BY score DESC LIMIT $top_k
        """
        rows = await neo4j_conn.execute_query(
            query, {"k": wider_k, "vec": query_vector, "bp_filter": bp_filter, "top_k": top_k}
        )
    else:
        query = f"""
        CALL db.index.vector.queryNodes('{VECTOR_INDEX_NAME}', $k, $vec)
        YIELD node AS c, score
        MATCH (bp:BusinessPlan)-[:HAS_TAB]->(tab:Tab)-[:HAS_CARD]->(c)
        RETURN bp.id AS bp_id, c.id AS card_id, c.title AS title,
               c.content_md AS content_md, tab.name AS tab_name, score
        """
        rows = await neo4j_conn.execute_query(
            query, {"k": top_k, "vec": query_vector}
        )
    return rows


# ─── helpers ───────────────────────────────────────────────────────────


def _card_text(card: Dict[str, Any]) -> str:
    """Build the embedding payload for a card.

    Format: `<title>\\n\\n<content>` — gives the title roughly equal weight
    via the embedder's positional sensitivity, which helps when content
    is short or generic.
    """
    title = (card.get("title") or "").strip()
    content = (card.get("content_md") or "").strip()
    if not title and not content:
        return ""
    if title and content:
        return f"{title}\n\n{content}"
    return title or content
