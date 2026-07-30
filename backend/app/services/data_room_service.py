"""
Data Room Service.

Manages user-uploaded and agent-generated documents for a business plan.
- Filesystem stores binary files (path: ./data-room/{bp_id}/{file_id}_{name})
- Neo4j stores metadata + auto-generated markdown summary as a property

Operations follow a two-phase commit pattern: Neo4j first, then filesystem.
On failure, Neo4j changes are rolled back.

Both users (via REST API) and agents (via LangChain tools) call into this service.
"""

import asyncio
import os
import uuid
import shutil
import logging
import re
from typing import Optional, Dict, Any, List, BinaryIO
from datetime import datetime, timezone

from app.core.neo4j_db import neo4j_conn
from app.skills import get_skill_registry

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

# Filesystem root for all data room files
DATA_ROOM_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data-room")
os.makedirs(DATA_ROOM_ROOT, exist_ok=True)

# Supported file types and their extraction handlers
SUPPORTED_EXTENSIONS = {
    "pdf", "docx", "doc", "xlsx", "xls", "pptx", "ppt",
    "png", "jpg", "jpeg", "txt", "md", "json", "csv",
    # Generated-artifact types (investor pack + sandbox snapshots)
    "py", "log",
}


def _sanitize_filename(name: str) -> str:
    """Sanitize a filename for safe storage."""
    name = re.sub(r"[^\w\s.-]", "_", name).strip()
    return name[:200] if len(name) > 200 else name


def _normalize_path(path: str) -> str:
    """Normalize a folder/file path. Always starts with /, no trailing slash."""
    if not path:
        return "/"
    path = path.strip()
    if not path.startswith("/"):
        path = "/" + path
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return path


def _file_extension(name: str) -> str:
    """Get lowercase extension without the dot."""
    if "." in name:
        return name.rsplit(".", 1)[1].lower()
    return ""


class DataRoomService:
    """Core CRUD logic for the data room."""

    def __init__(self):
        self._skill_registry = None

    def _get_registry(self):
        if self._skill_registry is None:
            self._skill_registry = get_skill_registry()
        return self._skill_registry

    # ─── Bootstrap ──────────────────────────────────────────────

    async def ensure_data_room(self, bp_id: str) -> Dict[str, Any]:
        """Get or create the DataRoom node for a business plan."""
        result = await neo4j_conn.execute_query(
            """
            MERGE (d:DataRoom {business_plan_id: $bp_id, platform: $platform})
            ON CREATE SET d.id = $id, d.created_at = datetime()
            RETURN d.id AS id, d.created_at AS created_at
            """,
            {"bp_id": bp_id, "platform": PLATFORM, "id": str(uuid.uuid4())},
        )
        return result[0] if result else {}

    # ─── Folder Operations ──────────────────────────────────────

    async def create_folder(
        self, bp_id: str, name: str, parent_path: str = "/", created_by: str = "user"
    ) -> Dict[str, Any]:
        """Create a folder. Returns folder metadata."""
        await self.ensure_data_room(bp_id)
        parent_path = _normalize_path(parent_path)
        name = _sanitize_filename(name)
        if not name:
            raise ValueError("Folder name cannot be empty")

        full_path = "/" + name if parent_path == "/" else f"{parent_path}/{name}"

        # Check if folder already exists
        existing = await neo4j_conn.execute_query(
            """
            MATCH (f:Folder {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id
            """,
            {"bp_id": bp_id, "path": full_path, "platform": PLATFORM},
        )
        if existing:
            return {"id": existing[0]["id"], "path": full_path, "name": name, "already_existed": True}

        folder_id = str(uuid.uuid4())

        # If parent is root, link to DataRoom; otherwise link to parent Folder
        if parent_path == "/":
            await neo4j_conn.execute_query(
                """
                MATCH (d:DataRoom {business_plan_id: $bp_id, platform: $platform})
                CREATE (f:Folder {
                    id: $id, name: $name, path: $path,
                    business_plan_id: $bp_id, platform: $platform,
                    parent_id: null, created_by: $created_by, created_at: datetime()
                })
                CREATE (d)-[:CONTAINS]->(f)
                """,
                {"bp_id": bp_id, "platform": PLATFORM, "id": folder_id,
                 "name": name, "path": full_path, "created_by": created_by},
            )
        else:
            parent = await neo4j_conn.execute_query(
                """
                MATCH (p:Folder {business_plan_id: $bp_id, path: $parent_path, platform: $platform})
                RETURN p.id AS id
                """,
                {"bp_id": bp_id, "parent_path": parent_path, "platform": PLATFORM},
            )
            if not parent:
                raise ValueError(f"Parent folder '{parent_path}' does not exist")
            parent_id = parent[0]["id"]
            await neo4j_conn.execute_query(
                """
                MATCH (p:Folder {id: $parent_id})
                CREATE (f:Folder {
                    id: $id, name: $name, path: $path,
                    business_plan_id: $bp_id, platform: $platform,
                    parent_id: $parent_id, created_by: $created_by, created_at: datetime()
                })
                CREATE (p)-[:CONTAINS]->(f)
                """,
                {"parent_id": parent_id, "bp_id": bp_id, "platform": PLATFORM,
                 "id": folder_id, "name": name, "path": full_path, "created_by": created_by},
            )

        return {"id": folder_id, "name": name, "path": full_path, "parent_path": parent_path}

    async def delete_folder(self, bp_id: str, folder_path: str) -> Dict[str, Any]:
        """Delete a folder and ALL its contents (files + subfolders)."""
        folder_path = _normalize_path(folder_path)
        if folder_path == "/":
            raise ValueError("Cannot delete root folder")

        # Get all files under this folder for filesystem + chunk cleanup
        files = await neo4j_conn.execute_query(
            """
            MATCH (root:Folder {business_plan_id: $bp_id, path: $path, platform: $platform})
            MATCH (root)-[:CONTAINS*0..]->(file:File)
            RETURN file.id AS id, file.storage_path AS storage_path
            """,
            {"bp_id": bp_id, "path": folder_path, "platform": PLATFORM},
        )

        # Remove RAG chunks for every descendant file BEFORE the node delete —
        # DETACH DELETE below only severs HAS_CHUNK, leaving chunks orphaned
        # (and still searchable) otherwise.
        file_ids = [f["id"] for f in files if f.get("id")]
        if file_ids:
            try:
                await neo4j_conn.execute_query(
                    "MATCH (c:FileChunk) WHERE c.file_id IN $ids DETACH DELETE c",
                    {"ids": file_ids},
                )
            except Exception as e:
                logger.warning(f"[file-rag] folder chunk cleanup failed: {e}")

        # Delete all nodes (folder + descendants + files)
        await neo4j_conn.execute_query(
            """
            MATCH (root:Folder {business_plan_id: $bp_id, path: $path, platform: $platform})
            CALL {
                WITH root
                MATCH (root)-[:CONTAINS*0..]->(node)
                DETACH DELETE node
            }
            DETACH DELETE root
            """,
            {"bp_id": bp_id, "path": folder_path, "platform": PLATFORM},
        )

        # Delete files from filesystem
        deleted_count = 0
        for f in files:
            sp = f.get("storage_path")
            if sp and os.path.exists(sp):
                try:
                    os.remove(sp)
                    deleted_count += 1
                except Exception as e:
                    logger.warning(f"Could not delete {sp}: {e}")

        return {"deleted_folder": folder_path, "files_deleted": deleted_count}

    async def rename_folder(self, bp_id: str, folder_path: str, new_name: str) -> Dict[str, Any]:
        """Rename a folder (no re-summarization needed for files inside)."""
        folder_path = _normalize_path(folder_path)
        new_name = _sanitize_filename(new_name)
        parent_path = "/" if "/" not in folder_path[1:] else "/" + "/".join(folder_path.strip("/").split("/")[:-1])
        new_path = "/" + new_name if parent_path == "/" else f"{parent_path}/{new_name}"

        # Update the folder name + path, AND update all descendant paths
        await neo4j_conn.execute_query(
            """
            MATCH (f:Folder {business_plan_id: $bp_id, path: $old_path, platform: $platform})
            SET f.name = $new_name, f.path = $new_path
            WITH f, $old_path AS old, $new_path AS new
            MATCH (f)-[:CONTAINS*1..]->(child)
            WHERE child.path STARTS WITH old + '/'
            SET child.path = new + substring(child.path, size(old))
            """,
            {"bp_id": bp_id, "platform": PLATFORM, "old_path": folder_path,
             "new_path": new_path, "new_name": new_name},
        )

        # Keep RAG chunks' denormalized paths in sync with the moved files.
        try:
            await neo4j_conn.execute_query(
                """
                MATCH (f:Folder {business_plan_id: $bp_id, path: $new_path, platform: $platform})
                MATCH (f)-[:CONTAINS*1..]->(child:File)-[:HAS_CHUNK]->(c:FileChunk)
                SET c.file_path = child.path
                """,
                {"bp_id": bp_id, "new_path": new_path, "platform": PLATFORM},
            )
        except Exception as e:
            logger.warning(f"[file-rag] chunk path sync failed after folder rename: {e}")

        return {"old_path": folder_path, "new_path": new_path, "new_name": new_name}

    # ─── File Operations ────────────────────────────────────────

    async def upload_file(
        self,
        bp_id: str,
        filename: str,
        binary_content: bytes,
        parent_path: str = "/",
        created_by: str = "user",
        source: str = "user_upload",
        skip_summary: bool = False,
    ) -> Dict[str, Any]:
        """Upload a binary file and create File node.

        Two-phase commit: Neo4j first, then filesystem. Generates summary unless skipped.
        """
        await self.ensure_data_room(bp_id)
        parent_path = _normalize_path(parent_path)
        filename = _sanitize_filename(filename)
        ext = _file_extension(filename)

        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported file type: .{ext}")

        file_id = str(uuid.uuid4())
        full_path = "/" + filename if parent_path == "/" else f"{parent_path}/{filename}"

        # Resolve parent
        parent_id = None
        if parent_path != "/":
            parent = await neo4j_conn.execute_query(
                "MATCH (p:Folder {business_plan_id: $bp_id, path: $path, platform: $platform}) RETURN p.id AS id",
                {"bp_id": bp_id, "path": parent_path, "platform": PLATFORM},
            )
            if not parent:
                raise ValueError(f"Parent folder '{parent_path}' does not exist")
            parent_id = parent[0]["id"]

        # Compute storage path
        bp_dir = os.path.join(DATA_ROOM_ROOT, bp_id)
        os.makedirs(bp_dir, exist_ok=True)
        storage_path = os.path.join(bp_dir, f"{file_id}_{filename}")

        # Phase 1: Create Neo4j node
        if parent_id:
            await neo4j_conn.execute_query(
                """
                MATCH (p:Folder {id: $parent_id})
                CREATE (f:File {
                    id: $id, name: $name, path: $path,
                    business_plan_id: $bp_id, platform: $platform,
                    parent_id: $parent_id, file_type: $ext,
                    file_size: $size, storage_path: $storage_path,
                    extraction_status: 'pending',
                    source: $source, created_by: $created_by,
                    created_at: datetime(), updated_at: datetime()
                })
                CREATE (p)-[:CONTAINS]->(f)
                """,
                {"parent_id": parent_id, "id": file_id, "name": filename, "path": full_path,
                 "bp_id": bp_id, "platform": PLATFORM, "ext": ext, "size": len(binary_content),
                 "storage_path": storage_path, "source": source, "created_by": created_by},
            )
        else:
            await neo4j_conn.execute_query(
                """
                MATCH (d:DataRoom {business_plan_id: $bp_id, platform: $platform})
                CREATE (f:File {
                    id: $id, name: $name, path: $path,
                    business_plan_id: $bp_id, platform: $platform,
                    parent_id: null, file_type: $ext,
                    file_size: $size, storage_path: $storage_path,
                    extraction_status: 'pending',
                    source: $source, created_by: $created_by,
                    created_at: datetime(), updated_at: datetime()
                })
                CREATE (d)-[:CONTAINS]->(f)
                """,
                {"bp_id": bp_id, "platform": PLATFORM, "id": file_id, "name": filename,
                 "path": full_path, "ext": ext, "size": len(binary_content),
                 "storage_path": storage_path, "source": source, "created_by": created_by},
            )

        # Phase 2: Save to filesystem
        try:
            with open(storage_path, "wb") as fh:
                fh.write(binary_content)
        except Exception as e:
            # Rollback Neo4j
            await neo4j_conn.execute_query("MATCH (f:File {id: $id}) DETACH DELETE f", {"id": file_id})
            raise IOError(f"Failed to save file: {e}")

        # Phase 3: Extract + summarize (best-effort, doesn't fail upload).
        # One extraction feeds both the LLM summary and the RAG chunk index.
        summary = None
        if not skip_summary:
            try:
                text, extract_meta = await self._extract_text(storage_path, filename, ext)
                # SkillResult.fail doesn't raise — a no-text, no-meta result IS
                # a failed extraction and must not be stamped 'extracted'.
                if text is None and not extract_meta:
                    raise ValueError("extraction produced no text")
                summary = await self._summarize_text(text, extract_meta, filename)
                await neo4j_conn.execute_query(
                    """
                    MATCH (f:File {id: $id})
                    SET f.markdown_summary = $summary, f.extraction_status = 'extracted', f.updated_at = datetime()
                    """,
                    {"id": file_id, "summary": summary},
                )
                if text:
                    # Fire-and-forget: embedding must not block the response
                    # (same posture as doc_classifier's schedule_classify).
                    from app.services import file_rag_service
                    asyncio.get_event_loop().create_task(
                        file_rag_service.index_file(bp_id, file_id, filename, full_path, text)
                    )
            except Exception as e:
                logger.warning(f"Summary generation failed for {filename}: {e}")
                await neo4j_conn.execute_query(
                    "MATCH (f:File {id: $id}) SET f.extraction_status = 'failed'",
                    {"id": file_id},
                )

        return {
            "id": file_id, "name": filename, "path": full_path, "parent_path": parent_path,
            "file_type": ext, "file_size": len(binary_content), "storage_path": storage_path,
            "markdown_summary": summary, "source": source,
        }

    async def save_text_file(
        self,
        bp_id: str,
        filename: str,
        content: str,
        parent_path: str = "/",
        summary: Optional[str] = None,
        created_by: str = "agent",
    ) -> Dict[str, Any]:
        """Save a text/markdown file (typically from agent). Summary may be provided.

        If no summary is provided, the content's first ~500 chars are used as a fallback.
        """
        # Ensure .md extension if no extension
        if not _file_extension(filename):
            filename += ".md"

        binary = content.encode("utf-8")
        result = await self.upload_file(
            bp_id, filename, binary, parent_path=parent_path,
            created_by=created_by, source="agent_generated",
            skip_summary=True,
        )

        # Use provided summary or fallback to first 500 chars
        if summary is None:
            summary = self._short_text_summary(content)

        await neo4j_conn.execute_query(
            """
            MATCH (f:File {id: $id})
            SET f.markdown_summary = $summary, f.extraction_status = 'extracted', f.updated_at = datetime()
            """,
            {"id": result["id"], "summary": summary},
        )
        result["markdown_summary"] = summary

        # Index agent-written text for semantic search (fire-and-forget).
        try:
            from app.services import file_rag_service
            asyncio.get_event_loop().create_task(
                file_rag_service.index_file(
                    bp_id, result["id"], result["name"], result["path"], content
                )
            )
        except Exception as e:
            logger.warning(f"[file-rag] could not schedule indexing: {e}")

        return result

    async def update_file(
        self,
        bp_id: str,
        file_path: str,
        new_content: bytes,
        new_summary: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update file content. REGENERATES summary unless one is provided."""
        file_path = _normalize_path(file_path)

        node = await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id, f.storage_path AS storage_path, f.name AS name, f.file_type AS ext
            """,
            {"bp_id": bp_id, "path": file_path, "platform": PLATFORM},
        )
        if not node:
            raise FileNotFoundError(f"File '{file_path}' not found")
        n = node[0]

        # Write new content
        with open(n["storage_path"], "wb") as fh:
            fh.write(new_content)

        # Regenerate summary + re-index chunks
        reindex_text: Optional[str] = None
        if new_summary is None:
            try:
                text, extract_meta = await self._extract_text(n["storage_path"], n["name"], n["ext"])
                new_summary = await self._summarize_text(text, extract_meta, n["name"])
                reindex_text = text
            except Exception as e:
                logger.warning(f"Summary regen failed for {n['name']}: {e}")
                new_summary = None
        elif n["ext"] in ("md", "txt", "json", "csv", "py", "log"):
            # Caller supplied the summary but the content changed — the old
            # chunks are stale for every directly-readable text type.
            reindex_text = new_content.decode("utf-8", errors="replace")
        if reindex_text:
            try:
                from app.services import file_rag_service
                asyncio.get_event_loop().create_task(
                    file_rag_service.index_file(bp_id, n["id"], n["name"], file_path, reindex_text)
                )
            except Exception as e:
                logger.warning(f"[file-rag] could not schedule re-indexing: {e}")

        # coalesce: a transient regen failure must NOT wipe the existing
        # good summary with an empty string.
        await neo4j_conn.execute_query(
            """
            MATCH (f:File {id: $id})
            SET f.markdown_summary = coalesce($summary, f.markdown_summary),
                f.file_size = $size,
                f.extraction_status = 'extracted', f.updated_at = datetime()
            """,
            {"id": n["id"], "summary": new_summary, "size": len(new_content)},
        )

        return {"id": n["id"], "path": file_path, "summary_regenerated": True, "summary": new_summary}

    async def delete_file(self, bp_id: str, file_path: str) -> Dict[str, Any]:
        """Delete a file (filesystem + Neo4j)."""
        file_path = _normalize_path(file_path)

        node = await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id, f.storage_path AS storage_path
            """,
            {"bp_id": bp_id, "path": file_path, "platform": PLATFORM},
        )
        if not node:
            raise FileNotFoundError(f"File '{file_path}' not found")
        n = node[0]

        try:
            if n["storage_path"] and os.path.exists(n["storage_path"]):
                os.remove(n["storage_path"])
        except Exception as e:
            logger.warning(f"Could not delete file {n['storage_path']}: {e}")

        # Remove RAG chunks first — DETACH DELETE on the File would orphan
        # them (still searchable, dangling file_id).
        try:
            from app.services import file_rag_service
            await file_rag_service.delete_file_chunks(n["id"])
        except Exception as e:
            logger.warning(f"[file-rag] chunk cleanup failed for {file_path}: {e}")

        await neo4j_conn.execute_query("MATCH (f:File {id: $id}) DETACH DELETE f", {"id": n["id"]})
        return {"deleted_file": file_path}

    async def move_file(self, bp_id: str, file_path: str, new_parent_path: str) -> Dict[str, Any]:
        """Move a file to another folder. NO re-summarization."""
        file_path = _normalize_path(file_path)
        new_parent_path = _normalize_path(new_parent_path)

        node = await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id, f.name AS name
            """,
            {"bp_id": bp_id, "path": file_path, "platform": PLATFORM},
        )
        if not node:
            raise FileNotFoundError(f"File '{file_path}' not found")
        n = node[0]
        new_path = "/" + n["name"] if new_parent_path == "/" else f"{new_parent_path}/{n['name']}"

        # Resolve new parent
        if new_parent_path == "/":
            parent_id = None
            parent_node_query = "MATCH (p:DataRoom {business_plan_id: $bp_id, platform: $platform})"
            params = {"bp_id": bp_id, "platform": PLATFORM, "id": n["id"], "new_path": new_path}
        else:
            parent = await neo4j_conn.execute_query(
                "MATCH (p:Folder {business_plan_id: $bp_id, path: $pp, platform: $platform}) RETURN p.id AS id",
                {"bp_id": bp_id, "pp": new_parent_path, "platform": PLATFORM},
            )
            if not parent:
                raise ValueError(f"Destination folder '{new_parent_path}' not found")
            parent_id = parent[0]["id"]
            parent_node_query = "MATCH (p:Folder {id: $parent_id})"
            params = {"parent_id": parent_id, "id": n["id"], "new_path": new_path}

        # Detach from old parent, attach to new one, update path/parent_id
        await neo4j_conn.execute_query(
            f"""
            MATCH (f:File {{id: $id}})
            OPTIONAL MATCH (old)-[r:CONTAINS]->(f)
            DELETE r
            WITH f
            {parent_node_query}
            CREATE (p)-[:CONTAINS]->(f)
            SET f.path = $new_path, f.parent_id = {'$parent_id' if parent_id else 'null'}, f.updated_at = datetime()
            """,
            params,
        )

        # Keep RAG chunks' denormalized path in sync.
        try:
            await neo4j_conn.execute_query(
                "MATCH (c:FileChunk {file_id: $id}) SET c.file_path = $new_path",
                {"id": n["id"], "new_path": new_path},
            )
        except Exception as e:
            logger.warning(f"[file-rag] chunk path sync failed after move: {e}")

        return {"old_path": file_path, "new_path": new_path}

    async def rename_file(self, bp_id: str, file_path: str, new_name: str) -> Dict[str, Any]:
        """Rename a file. NO re-summarization. Renames on filesystem too."""
        file_path = _normalize_path(file_path)
        new_name = _sanitize_filename(new_name)

        node = await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id, f.storage_path AS storage_path
            """,
            {"bp_id": bp_id, "path": file_path, "platform": PLATFORM},
        )
        if not node:
            raise FileNotFoundError(f"File '{file_path}' not found")
        n = node[0]

        parent_path = "/" if "/" not in file_path[1:] else "/" + "/".join(file_path.strip("/").split("/")[:-1])
        new_path = "/" + new_name if parent_path == "/" else f"{parent_path}/{new_name}"

        # Rename on filesystem (keep file_id prefix)
        old_storage = n["storage_path"]
        new_storage = os.path.join(os.path.dirname(old_storage), f"{n['id']}_{new_name}")
        try:
            if old_storage and os.path.exists(old_storage):
                os.rename(old_storage, new_storage)
        except Exception as e:
            logger.warning(f"FS rename failed: {e}")
            new_storage = old_storage

        await neo4j_conn.execute_query(
            """
            MATCH (f:File {id: $id})
            SET f.name = $new_name, f.path = $new_path,
                f.storage_path = $new_storage, f.updated_at = datetime()
            """,
            {"id": n["id"], "new_name": new_name, "new_path": new_path, "new_storage": new_storage},
        )

        # Keep RAG chunks' denormalized name/path in sync so search results
        # cite the current location.
        try:
            await neo4j_conn.execute_query(
                """
                MATCH (c:FileChunk {file_id: $id})
                SET c.file_name = $new_name, c.file_path = $new_path
                """,
                {"id": n["id"], "new_name": new_name, "new_path": new_path},
            )
        except Exception as e:
            logger.warning(f"[file-rag] chunk sync failed after rename: {e}")

        return {"old_path": file_path, "new_path": new_path}

    # ─── Listing ────────────────────────────────────────────────

    async def list_data_room(self, bp_id: str, folder_path: str = "/") -> Dict[str, Any]:
        """List contents of a folder (or root). Returns files WITH summaries inline."""
        folder_path = _normalize_path(folder_path)

        if folder_path == "/":
            # Root level
            folders = await neo4j_conn.execute_query(
                """
                MATCH (d:DataRoom {business_plan_id: $bp_id, platform: $platform})-[:CONTAINS]->(f:Folder)
                RETURN f.id AS id, f.name AS name, f.path AS path, f.created_at AS created_at,
                       f.created_by AS created_by
                ORDER BY f.name
                """,
                {"bp_id": bp_id, "platform": PLATFORM},
            )
            files = await neo4j_conn.execute_query(
                """
                MATCH (d:DataRoom {business_plan_id: $bp_id, platform: $platform})-[:CONTAINS]->(f:File)
                RETURN f.id AS id, f.name AS name, f.path AS path,
                       f.file_type AS file_type, f.file_size AS file_size,
                       f.markdown_summary AS summary, f.source AS source,
                       f.extraction_status AS extraction_status,
                       f.created_at AS created_at, f.created_by AS created_by
                ORDER BY f.name
                """,
                {"bp_id": bp_id, "platform": PLATFORM},
            )
        else:
            folders = await neo4j_conn.execute_query(
                """
                MATCH (parent:Folder {business_plan_id: $bp_id, path: $path, platform: $platform})-[:CONTAINS]->(f:Folder)
                RETURN f.id AS id, f.name AS name, f.path AS path, f.created_at AS created_at,
                       f.created_by AS created_by
                ORDER BY f.name
                """,
                {"bp_id": bp_id, "path": folder_path, "platform": PLATFORM},
            )
            files = await neo4j_conn.execute_query(
                """
                MATCH (parent:Folder {business_plan_id: $bp_id, path: $path, platform: $platform})-[:CONTAINS]->(f:File)
                RETURN f.id AS id, f.name AS name, f.path AS path,
                       f.file_type AS file_type, f.file_size AS file_size,
                       f.markdown_summary AS summary, f.source AS source,
                       f.extraction_status AS extraction_status,
                       f.created_at AS created_at, f.created_by AS created_by
                ORDER BY f.name
                """,
                {"bp_id": bp_id, "path": folder_path, "platform": PLATFORM},
            )

        return {
            "folder_path": folder_path,
            "folders": folders,
            "files": files,
        }

    async def list_all_files(self, bp_id: str) -> List[Dict[str, Any]]:
        """List ALL files across the entire data room (flat). Includes summaries."""
        return await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, platform: $platform})
            RETURN f.id AS id, f.name AS name, f.path AS path,
                   f.file_type AS file_type, f.file_size AS file_size,
                   f.markdown_summary AS summary, f.source AS source,
                   f.created_at AS created_at, f.created_by AS created_by
            ORDER BY f.path
            """,
            {"bp_id": bp_id, "platform": PLATFORM},
        )

    # ─── Reading ────────────────────────────────────────────────

    async def get_file_metadata(self, bp_id: str, file_path: str) -> Optional[Dict[str, Any]]:
        """Get full metadata for a file."""
        file_path = _normalize_path(file_path)
        result = await neo4j_conn.execute_query(
            """
            MATCH (f:File {business_plan_id: $bp_id, path: $path, platform: $platform})
            RETURN f.id AS id, f.name AS name, f.path AS path,
                   f.file_type AS file_type, f.file_size AS file_size,
                   f.markdown_summary AS summary, f.storage_path AS storage_path,
                   f.source AS source, f.created_by AS created_by,
                   f.created_at AS created_at, f.updated_at AS updated_at
            """,
            {"bp_id": bp_id, "path": file_path, "platform": PLATFORM},
        )
        return result[0] if result else None

    async def read_file_content(self, bp_id: str, file_path: str) -> Dict[str, Any]:
        """Read full file content (text extraction for binary, raw for text)."""
        meta = await self.get_file_metadata(bp_id, file_path)
        if not meta:
            raise FileNotFoundError(f"File '{file_path}' not found")

        ext = meta["file_type"]
        storage = meta["storage_path"]

        if not storage or not os.path.exists(storage):
            raise FileNotFoundError(f"File missing on disk: {storage}")

        # Text formats: read directly
        if ext in ("md", "txt", "json", "csv"):
            with open(storage, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
            return {"path": file_path, "name": meta["name"], "content": content, "format": ext}

        # Binary: use extraction skill
        registry = self._get_registry()
        result = await registry.execute_tool(
            "extract_from_document", file_path=storage, filename=meta["name"]
        )
        if result.status == "success":
            return {"path": file_path, "name": meta["name"], "content": result.data, "format": ext}
        return {"path": file_path, "name": meta["name"], "content": None,
                "format": ext, "error": getattr(result, "message", "extraction failed")}

    # ─── Summary Generation ─────────────────────────────────────

    def _short_text_summary(self, text: str, max_chars: int = 500) -> str:
        """Quick summary for text/markdown — first non-empty paragraphs."""
        text = (text or "").strip()
        if len(text) <= max_chars:
            return text
        # Cut at the nearest paragraph break before max_chars
        cut = text[:max_chars]
        if "\n\n" in cut:
            cut = cut.rsplit("\n\n", 1)[0]
        return cut + "\n\n..."

    async def _extract_text(
        self, storage_path: str, filename: str, ext: str
    ) -> tuple[Optional[str], Dict[str, Any]]:
        """Extract a file's full text once. Returns (raw_text, extract_meta).

        md/txt read directly; binary formats go through the extraction skill
        (PyPDF2 / python-docx / python-pptx / pandas).
        """
        if ext in ("md", "txt"):
            try:
                with open(storage_path, "r", encoding="utf-8", errors="replace") as fh:
                    return fh.read(), {}
            except Exception:
                return None, {}

        registry = self._get_registry()
        result = await registry.execute_tool(
            "extract_from_document", file_path=storage_path, filename=filename
        )
        if result.status != "success":
            return None, {}
        data = result.data or {}
        return (data.get("raw_text") or None), data

    async def _summarize_text(
        self, text: Optional[str], extract_meta: Dict[str, Any], filename: str
    ) -> Optional[str]:
        """Real LLM summary of a document, with the deterministic stub as
        fallback (no API key, tiny documents, or LLM failure).

        The summary is entrepreneur- AND agent-facing: it's what the data-room
        UI shows per file, and what grounds the co-author before it reads the
        full content.
        """
        if text is None and not extract_meta:
            return None

        # Tiny documents don't need an LLM pass.
        if text and len(text.split()) >= 80:
            try:
                from app.core.llm_provider import build_chat_model

                model = build_chat_model("analysis", enable_native_search=False)
                prompt = (
                    "You are summarizing a document uploaded to a business plan's "
                    "data room. Write a concise markdown summary:\n"
                    "- one bold opening line saying what this document IS\n"
                    "- 4-7 bullet points with the most decision-relevant facts "
                    "(numbers, dates, names — keep them exact)\n"
                    "- if financial/tabular, state what the data covers\n"
                    "No preamble, no code fences.\n\n"
                    f"FILENAME: {filename}\n\nDOCUMENT (may be truncated):\n"
                    f"{text[:6000]}"
                )
                resp = await model.ainvoke(prompt)
                content = (getattr(resp, "content", None) or "").strip()
                if content:
                    return f"## {filename}\n\n{content}"
            except Exception as e:
                logger.warning(f"LLM summary failed for {filename}, using stub: {e}")

        # Deterministic fallback — previous behavior, kept verbatim.
        lines = [f"## {filename}", ""]
        if extract_meta.get("company_name"):
            lines.append(f"**Company**: {extract_meta['company_name']}")
        if extract_meta.get("industry"):
            lines.append(f"**Industry**: {extract_meta['industry']}")
        if extract_meta.get("financial_data"):
            fd = extract_meta["financial_data"]
            lines.append(f"**Data**: {fd.get('row_count','?')} rows, {len(fd.get('columns',[]))} columns")
        if text:
            preview = self._short_text_summary(text, max_chars=400)
            lines.append("")
            lines.append("### Preview")
            lines.append(preview)
        return "\n".join(lines)


# Singleton
_data_room_service = None


def get_data_room_service() -> DataRoomService:
    global _data_room_service
    if _data_room_service is None:
        _data_room_service = DataRoomService()
    return _data_room_service
