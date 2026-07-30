"""
File RAG — semantic search over data-room documents.

Extends the Card-embedding pattern (`embedding_service`) to uploaded files:
extracted text is chunked, embedded with the same all-MiniLM-L6-v2 model, and
stored on dedicated (:FileChunk) nodes under a cosine vector index. A separate
label (rather than :File.embedding) keeps chunked RAG clean and avoids
colliding with the investor-storage :File population that shares the label.

Graph shape:
    (:File {id})-[:HAS_CHUNK]->(:FileChunk {id, file_id, business_plan_id,
                                            platform, chunk_index, text,
                                            file_name, file_path, embedding})

Consumed by the `search_data_room` agent tool (deepagents/data_room_tools.py),
which finally lifts the 8000-char `read_data_room_file` cap as the only access
path into uploaded documents.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List

from app.core.neo4j_db import neo4j_conn
from app.services import embedding_service

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

FILE_CHUNK_INDEX = "filechunk_embedding_idx"

# ~1200 chars per chunk with 200 overlap keeps chunks within the model's
# useful context while preserving continuity across boundaries.
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 200


def _chunk_text(text: str) -> List[str]:
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= CHUNK_SIZE:
        return [text]
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        # Prefer to break on a paragraph/sentence boundary near the end.
        window = text[start:end]
        if end < len(text):
            for sep in ("\n\n", "\n", ". "):
                idx = window.rfind(sep)
                if idx > CHUNK_SIZE // 2:
                    end = start + idx + len(sep)
                    window = text[start:end]
                    break
        chunks.append(window.strip())
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return [c for c in chunks if c]


async def ensure_file_chunk_index() -> None:
    """Idempotently create the vector index for file chunks."""
    try:
        await neo4j_conn.execute_query(
            f"""
            CREATE VECTOR INDEX {FILE_CHUNK_INDEX} IF NOT EXISTS
            FOR (c:FileChunk) ON (c.embedding)
            OPTIONS {{indexConfig: {{
                `vector.dimensions`: {embedding_service.EMBED_DIM},
                `vector.similarity_function`: 'cosine'
            }}}}
            """
        )
        logger.info(f"Vector index {FILE_CHUNK_INDEX} ensured")
    except Exception as e:
        logger.warning(f"Could not ensure {FILE_CHUNK_INDEX}: {e}")


# Per-file serialization: index_file is delete-then-insert; two concurrent
# fire-and-forget runs for the same file would interleave and leave a mix of
# stale and fresh chunks.
_file_locks: Dict[str, "asyncio.Lock"] = {}


def _lock_for(file_id: str):
    import asyncio

    lock = _file_locks.get(file_id)
    if lock is None:
        lock = asyncio.Lock()
        _file_locks[file_id] = lock
    return lock


async def delete_file_chunks(file_id: str) -> None:
    """Remove all chunks for a file (on delete or before re-index).

    Matches on the chunk's own denormalized ``file_id`` — NOT via the parent
    :File node — so orphaned chunks (parent already deleted) are cleaned too.
    """
    await neo4j_conn.execute_query(
        "MATCH (c:FileChunk {file_id: $file_id}) DETACH DELETE c",
        {"file_id": file_id},
    )


async def index_file(
    bp_id: str,
    file_id: str,
    file_name: str,
    file_path: str,
    text: str,
) -> int:
    """Chunk + embed a file's extracted text. Returns the chunk count.

    Re-indexing is safe: existing chunks are removed first. Never raises —
    indexing is a best-effort enrichment that must not fail uploads.
    """
    try:
        async with _lock_for(file_id):
            return await _index_file_locked(bp_id, file_id, file_name, file_path, text)
    except Exception as e:
        logger.warning(f"[file-rag] indexing failed for {file_name} (non-fatal): {e}")
        return 0


async def _index_file_locked(
    bp_id: str,
    file_id: str,
    file_name: str,
    file_path: str,
    text: str,
) -> int:
    try:
        chunks = _chunk_text(text)
        if not chunks:
            await delete_file_chunks(file_id)
            return 0
        # Encode BEFORE deleting existing chunks: if the model is unavailable
        # (encode returns degenerate all-zero vectors) we must not destroy the
        # previously searchable chunks.
        vectors = await embedding_service.encode(chunks)
        if not vectors or all(not any(v) for v in vectors):
            logger.warning(
                f"[file-rag] degenerate embeddings for {file_name} — "
                "keeping existing chunks"
            )
            return 0
        await delete_file_chunks(file_id)
        for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
            await neo4j_conn.execute_query(
                """
                MATCH (f:File {id: $file_id})
                CREATE (c:FileChunk {
                    id: $chunk_id,
                    file_id: $file_id,
                    business_plan_id: $bp_id,
                    platform: $platform,
                    chunk_index: $idx,
                    text: $text,
                    file_name: $file_name,
                    file_path: $file_path,
                    created_at: datetime()
                })
                CREATE (f)-[:HAS_CHUNK]->(c)
                WITH c
                CALL db.create.setNodeVectorProperty(c, 'embedding', $vec)
                """,
                {
                    "file_id": file_id,
                    "chunk_id": str(uuid.uuid4()),
                    "bp_id": bp_id,
                    "platform": PLATFORM,
                    "idx": i,
                    "text": chunk,
                    "file_name": file_name,
                    "file_path": file_path,
                    "vec": vec,
                },
            )
        logger.info(f"[file-rag] indexed {len(chunks)} chunk(s) for {file_name}")
        return len(chunks)
    except Exception as e:
        logger.warning(f"[file-rag] indexing failed for {file_name} (non-fatal): {e}")
        return 0


async def search_file_chunks(
    bp_id: str, query: str, top_k: int = 5
) -> List[Dict[str, Any]]:
    """Semantic search over this BP's file chunks.

    Over-fetches then post-filters by bp_id + platform (Neo4j < 5.18 has no
    index pre-filtering — same approach as `embedding_service.search_cards`).
    """
    if not query.strip():
        return []
    try:
        [qvec] = await embedding_service.encode([query])
        wider_k = max(top_k * 4, top_k + 20)
        rows = await neo4j_conn.execute_query(
            f"""
            CALL db.index.vector.queryNodes('{FILE_CHUNK_INDEX}', $k, $vec)
            YIELD node AS c, score
            WHERE c.business_plan_id = $bp_id AND c.platform = $platform
            RETURN c.file_name AS file_name, c.file_path AS file_path,
                   c.chunk_index AS chunk_index, c.text AS text, score
            ORDER BY score DESC
            LIMIT $top_k
            """,
            {"k": wider_k, "vec": qvec, "bp_id": bp_id, "platform": PLATFORM, "top_k": top_k},
        )
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"[file-rag] search failed: {e}")
        return []
