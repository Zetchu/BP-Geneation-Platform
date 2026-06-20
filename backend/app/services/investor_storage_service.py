"""
Investor Storage Service.

Per-investor document storage — methodologies, templates, references, and
generated artefacts. Mirrors the data_room_service pattern (filesystem +
Neo4j metadata + auto-summary), but scoped to a single investor rather
than a BP.

Why a sibling service rather than generalising data_room_service:
  - data_room_service is 700+ lines, deeply bp_id-keyed; in-place rewrite
    risks regressing the entrepreneur Data Room
  - this service can reuse the pure helpers (_sanitize_filename,
    _short_text_summary, _generate_summary) without duplication

Schema:
    (:InvestorStorage {investor_id, platform, created_at})
        -[:CONTAINS]-> (:File {
            id, name, investor_id, platform, file_type, file_size,
            storage_path, extraction_status,
            kind: 'template'|'methodology'|'reference'|'artefact'|'unclassified',
            manual_kind: bool,
            classification_confidence?: float,
            classification_rationale?: str,
            markdown_summary?: str,
            created_at, updated_at, source, created_by
        })

Disk layout: ./data-room/investor/<investor_id>/<file_id>_<filename>
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn
from app.services.data_room_service import (
    DATA_ROOM_ROOT,
    SUPPORTED_EXTENSIONS,
    _file_extension,
    _sanitize_filename,
)

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

INVESTOR_STORAGE_ROOT = os.path.join(DATA_ROOM_ROOT, "investor")
os.makedirs(INVESTOR_STORAGE_ROOT, exist_ok=True)

VALID_KINDS = {"template", "methodology", "reference", "artefact", "unclassified"}


class InvestorStorageService:
    """CRUD for files in an investor's per-account storage."""

    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    async def ensure_storage(self, investor_id: str) -> Dict[str, Any]:
        """Idempotent — returns the :InvestorStorage node for this investor."""
        if not neo4j_conn.is_connected():
            raise RuntimeError("Neo4j unavailable")
        rows = await neo4j_conn.execute_query(
            """
            MATCH (i:Investor {id: $investor_id, platform: $platform})
            MERGE (s:InvestorStorage {investor_id: $investor_id, platform: $platform})
                ON CREATE SET s.created_at = datetime()
            MERGE (i)-[:HAS_STORAGE]->(s)
            RETURN s.investor_id AS investor_id, toString(s.created_at) AS created_at
            """,
            {"investor_id": investor_id, "platform": PLATFORM},
        )
        if not rows:
            raise ValueError(f"Investor {investor_id} not found")
        return rows[0]

    async def upload_file(
        self,
        investor_id: str,
        filename: str,
        binary_content: bytes,
        kind: str = "unclassified",
        source: str = "user_upload",
        created_by: str = "user",
    ) -> Dict[str, Any]:
        """Upload a binary file. Two-phase commit (Neo4j → fs).

        `kind` defaults to 'unclassified'; the classifier service runs
        async after upload and updates it. Pass `kind='artefact'` directly
        for agent-generated files (transform outputs).
        """
        if not neo4j_conn.is_connected():
            raise RuntimeError("Neo4j unavailable")
        if kind not in VALID_KINDS:
            raise ValueError(f"Invalid kind '{kind}'")
        await self.ensure_storage(investor_id)
        filename = _sanitize_filename(filename)
        ext = _file_extension(filename)
        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported file type: .{ext}")

        file_id = str(uuid.uuid4())
        inv_dir = os.path.join(INVESTOR_STORAGE_ROOT, investor_id)
        os.makedirs(inv_dir, exist_ok=True)
        storage_path = os.path.join(inv_dir, f"{file_id}_{filename}")

        # Phase 1: Neo4j
        await neo4j_conn.execute_query(
            """
            MATCH (s:InvestorStorage {investor_id: $investor_id, platform: $platform})
            CREATE (f:File {
                id: $id, name: $name,
                investor_id: $investor_id, platform: $platform,
                file_type: $ext, file_size: $size,
                storage_path: $storage_path,
                extraction_status: 'pending',
                kind: $kind, manual_kind: false,
                source: $source, created_by: $created_by,
                created_at: datetime(), updated_at: datetime()
            })
            CREATE (s)-[:CONTAINS]->(f)
            """,
            {
                "investor_id": investor_id,
                "platform": PLATFORM,
                "id": file_id,
                "name": filename,
                "ext": ext,
                "size": len(binary_content),
                "storage_path": storage_path,
                "kind": kind,
                "source": source,
                "created_by": created_by,
            },
        )

        # Phase 2: filesystem
        try:
            with open(storage_path, "wb") as fh:
                fh.write(binary_content)
        except Exception as e:
            await neo4j_conn.execute_query(
                "MATCH (f:File {id: $id}) DETACH DELETE f", {"id": file_id}
            )
            raise IOError(f"Failed to save file: {e}")

        return await self._row_to_dict(file_id)

    async def list_files(
        self,
        investor_id: str,
        kind: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return []
        if kind and kind not in VALID_KINDS:
            raise ValueError(f"Invalid kind filter '{kind}'")
        params = {"investor_id": investor_id, "platform": PLATFORM}
        kind_filter = ""
        if kind:
            kind_filter = "AND f.kind = $kind"
            params["kind"] = kind
        query = f"""
        MATCH (s:InvestorStorage {{investor_id: $investor_id, platform: $platform}})
              -[:CONTAINS]->(f:File)
        WHERE 1=1 {kind_filter}
        RETURN f.id AS id, f.name AS name, f.file_type AS file_type,
               f.file_size AS file_size, f.kind AS kind,
               f.manual_kind AS manual_kind,
               f.classification_confidence AS classification_confidence,
               f.classification_rationale AS classification_rationale,
               f.markdown_summary AS markdown_summary,
               f.extraction_status AS extraction_status,
               f.source AS source, f.created_by AS created_by,
               toString(f.created_at) AS created_at,
               toString(f.updated_at) AS updated_at
        ORDER BY f.created_at DESC
        """
        return await neo4j_conn.execute_query(query, params)

    async def get_file(self, investor_id: str, file_id: str) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return None
        rows = await neo4j_conn.execute_query(
            """
            MATCH (s:InvestorStorage {investor_id: $investor_id, platform: $platform})
                  -[:CONTAINS]->(f:File {id: $id})
            RETURN f.id AS id, f.name AS name, f.file_type AS file_type,
                   f.file_size AS file_size, f.storage_path AS storage_path,
                   f.kind AS kind, f.manual_kind AS manual_kind,
                   f.classification_confidence AS classification_confidence,
                   f.classification_rationale AS classification_rationale,
                   f.markdown_summary AS markdown_summary,
                   f.extraction_status AS extraction_status,
                   toString(f.created_at) AS created_at
            """,
            {"investor_id": investor_id, "platform": PLATFORM, "id": file_id},
        )
        return rows[0] if rows else None

    async def delete_file(self, investor_id: str, file_id: str) -> bool:
        meta = await self.get_file(investor_id, file_id)
        if not meta:
            return False
        # Phase 1: Neo4j
        await neo4j_conn.execute_query(
            """
            MATCH (s:InvestorStorage {investor_id: $investor_id, platform: $platform})
                  -[:CONTAINS]->(f:File {id: $id})
            DETACH DELETE f
            """,
            {"investor_id": investor_id, "platform": PLATFORM, "id": file_id},
        )
        # Phase 2: filesystem (best-effort; orphan disk file isn't fatal)
        sp = meta.get("storage_path")
        if sp and os.path.exists(sp):
            try:
                os.remove(sp)
            except OSError:
                logger.warning(f"Could not remove disk file {sp}")
        return True

    async def set_kind(
        self,
        investor_id: str,
        file_id: str,
        kind: str,
        manual: bool = True,
        confidence: Optional[float] = None,
        rationale: Optional[str] = None,
    ) -> bool:
        if kind not in VALID_KINDS:
            raise ValueError(f"Invalid kind '{kind}'")
        rows = await neo4j_conn.execute_query(
            """
            MATCH (s:InvestorStorage {investor_id: $investor_id, platform: $platform})
                  -[:CONTAINS]->(f:File {id: $id})
            SET f.kind = $kind,
                f.manual_kind = $manual,
                f.classification_confidence = $confidence,
                f.classification_rationale = $rationale,
                f.updated_at = datetime()
            RETURN f.id AS id
            """,
            {
                "investor_id": investor_id,
                "platform": PLATFORM,
                "id": file_id,
                "kind": kind,
                "manual": manual,
                "confidence": confidence,
                "rationale": rationale,
            },
        )
        return bool(rows)

    async def set_summary(
        self,
        file_id: str,
        markdown_summary: Optional[str],
        status: str = "extracted",
    ) -> None:
        """Called by the doc classifier after async extraction."""
        await neo4j_conn.execute_query(
            """
            MATCH (f:File {id: $id})
            SET f.markdown_summary = $summary,
                f.extraction_status = $status,
                f.updated_at = datetime()
            """,
            {"id": file_id, "summary": markdown_summary, "status": status},
        )

    async def read_file_content(
        self,
        investor_id: str,
        file_id: str,
    ) -> Dict[str, Any]:
        """Returns metadata + raw bytes (for download endpoints)."""
        meta = await self.get_file(investor_id, file_id)
        if not meta:
            raise ValueError("File not found")
        sp = meta.get("storage_path")
        if not sp or not os.path.exists(sp):
            raise FileNotFoundError(f"Disk file missing: {sp}")
        with open(sp, "rb") as fh:
            content = fh.read()
        return {**meta, "content": content}

    async def _row_to_dict(self, file_id: str) -> Dict[str, Any]:
        rows = await neo4j_conn.execute_query(
            """
            MATCH (f:File {id: $id})
            RETURN f.id AS id, f.name AS name, f.file_type AS file_type,
                   f.file_size AS file_size, f.kind AS kind,
                   f.manual_kind AS manual_kind, f.source AS source,
                   f.extraction_status AS extraction_status,
                   toString(f.created_at) AS created_at
            """,
            {"id": file_id},
        )
        return rows[0] if rows else {}


_singleton: Optional[InvestorStorageService] = None


def get_investor_storage_service() -> InvestorStorageService:
    global _singleton
    if _singleton is None:
        _singleton = InvestorStorageService()
    return _singleton
