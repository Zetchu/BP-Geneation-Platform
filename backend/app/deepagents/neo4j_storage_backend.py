"""
Neo4j Storage Backend for Deep Agents.

Maps Deep Agents file operations (ls, read, write, edit) to Neo4j Tab/Card CRUD.
Path convention: /{tab-slug}/{card-title-slugified}.md

The agent sees the business plan as a filesystem:
  /executive-summary/
  /executive-summary/overview.md
  /market-analysis/
  /market-analysis/market-size.md
  ...
"""

import re
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from deepagents.backends.protocol import (
    BackendProtocol,
    EditResult,
    FileData,
    FileInfo,
    GlobResult,
    GrepResult,
    GrepMatch,
    LsResult,
    ReadResult,
    WriteResult,
)

from app.core.neo4j_db import neo4j_conn
from app.services.websocket_service import get_websocket_service

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"


def slugify(text: str) -> str:
    """Convert text to a URL-friendly slug."""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[\s_]+', '-', text)
    text = re.sub(r'-+', '-', text)
    return text.strip('-')


def unslugify(slug: str) -> str:
    """Convert a slug back to title case."""
    return slug.replace('-', ' ').title()


def parse_bp_path(path: str) -> tuple:
    """Parse a business plan file path into (tab_slug, card_title, is_dir).

    Examples:
        "/" -> (None, None, True)
        "/executive-summary/" -> ("executive-summary", None, True)
        "/executive-summary/overview.md" -> ("executive-summary", "Overview", False)
    """
    path = path.strip("/")

    if not path:
        return (None, None, True)

    parts = path.split("/", 1)
    tab_slug = parts[0]

    if len(parts) == 1:
        # Could be a directory (tab) or a file
        if tab_slug.endswith(".md"):
            # Root-level file — not supported
            return (None, None, False)
        return (tab_slug, None, True)

    filename = parts[1]
    if filename.endswith(".md"):
        card_title = unslugify(filename[:-3])  # Remove .md
    else:
        card_title = unslugify(filename)

    return (tab_slug, card_title, False)


class Neo4jStorageBackend(BackendProtocol):
    """Backend that maps file operations to Neo4j Tab/Card nodes.

    Each business plan is presented as a directory tree:
    /{tab-slug}/{card-title-slugified}.md

    Requires bp_id to know which business plan to operate on.
    """

    def __init__(self, bp_id: str):
        self.bp_id = bp_id
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_time: Optional[datetime] = None
        # Write guard state
        self._hitl_call_count: int = 0       # HITL tools called across all turns
        self._hitl_this_turn: int = 0        # HITL tools called THIS turn (max 1)
        self._cards_written_this_turn: int = 0  # Cards written in current user turn
        self._max_cards_per_turn: int = 3    # Max cards before must ask user
        self._existing_bp_checked: bool = False  # Whether we've checked for existing cards

    def _invalidate_cache(self):
        self._cache = None
        self._cache_time = None

    def reset_turn_counter(self):
        """Called at the start of each user message to reset per-turn limits."""
        self._cards_written_this_turn = 0
        self._hitl_this_turn = 0

    def reset_conversation_state(self):
        """Full reset for a new conversation — clears ALL accumulated state."""
        self._hitl_call_count = 0
        self._hitl_this_turn = 0
        self._cards_written_this_turn = 0
        self._existing_bp_checked = False

    def record_hitl_call(self):
        """Called when a HITL tool is invoked. Returns True if allowed, False if blocked."""
        if self._hitl_this_turn >= 1:
            return False  # Only one HITL tool per turn
        self._hitl_this_turn += 1
        self._hitl_call_count += 1
        return True

    async def _publish_change(self, entity_type: str, entity_id: str, change_type: str,
                               data: Optional[Dict[str, Any]] = None) -> None:
        """Publish a data change event via WebSocket for real-time UI updates."""
        try:
            ws_service = get_websocket_service()
            await ws_service.publish_data_change(
                entity_type=entity_type,
                entity_id=entity_id,
                change_type=change_type,
                data=data or {},
                business_plan_id=self.bp_id,
            )
        except Exception as e:
            logger.debug(f"WebSocket publish failed (non-critical): {e}")
        self._cache_time = None

    async def _get_bp_structure(self) -> Dict[str, Any]:
        """Get the full BP structure from Neo4j, with short-lived cache."""
        now = datetime.now(timezone.utc)
        if (
            self._cache is not None
            and self._cache_time is not None
            and (now - self._cache_time).total_seconds() < 5
        ):
            return self._cache

        bp_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        RETURN bp.id AS id, bp.title AS title, bp.status AS status
        """
        bp_result = await neo4j_conn.execute_query(bp_query, {
            "bp_id": self.bp_id,
            "platform": PLATFORM,
        })
        if not bp_result:
            return {"tabs": []}

        tabs_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {platform: $platform})
        OPTIONAL MATCH (t)-[:HAS_CARD]->(c:Card)
        RETURN t.id AS tab_id,
               t.name AS tab_name,
               t.slug AS tab_slug,
               t.order_index AS tab_order,
               COLLECT({
                   id: c.id,
                   title: c.title,
                   content_md: c.content_md,
                   layout: COALESCE(c.layout, 'full'),
                   order_index: c.order_index
               }) AS cards
        ORDER BY t.order_index
        """
        tabs_result = await neo4j_conn.execute_query(tabs_query, {
            "bp_id": self.bp_id,
            "platform": PLATFORM,
        })

        tabs = []
        for row in tabs_result:
            cards = [c for c in row["cards"] if c.get("id")]
            cards.sort(key=lambda x: x.get("order_index") or 0)
            tabs.append({
                "id": row["tab_id"],
                "name": row["tab_name"],
                "slug": row["tab_slug"],
                "order_index": row["tab_order"],
                "cards": cards,
            })

        structure = {"tabs": tabs}
        self._cache = structure
        self._cache_time = now

        # Auto-detect existing BPs — bypass intake guard for returning users
        if not self._existing_bp_checked:
            total_cards = sum(len(tab.get("cards", [])) for tab in tabs)
            if total_cards > 0:
                self._hitl_call_count = max(self._hitl_call_count, 1)
            self._existing_bp_checked = True

        return structure

    def _find_tab(self, structure: Dict, tab_slug: str) -> Optional[Dict]:
        for tab in structure["tabs"]:
            if tab["slug"] == tab_slug:
                return tab
        return None

    def _find_card(self, tab: Dict, card_title: str) -> Optional[Dict]:
        for card in tab.get("cards", []):
            if card.get("title", "").lower() == card_title.lower():
                return card
        return None

    # -- ls ------------------------------------------------------------------

    def ls(self, path: str) -> LsResult:
        """Synchronous ls — delegates to async via event loop."""
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.als(path))
        # If inside an event loop, this needs to be called via als
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, self.als(path)).result()

    async def als(self, path: str) -> LsResult:
        """List tabs or cards in the business plan."""
        try:
            structure = await self._get_bp_structure()
            tab_slug, card_title, is_dir = parse_bp_path(path)

            if tab_slug is None:
                # Root: list all tabs as directories
                entries: List[FileInfo] = []
                for tab in structure["tabs"]:
                    entries.append({
                        "path": f"/{tab['slug']}/",
                        "is_dir": True,
                        "size": len(tab.get("cards", [])),
                    })
                return LsResult(entries=entries)

            # List cards in a specific tab
            tab = self._find_tab(structure, tab_slug)
            if tab is None:
                return LsResult(error=f"Tab '{tab_slug}' not found")

            entries = []
            for card in tab.get("cards", []):
                content = card.get("content_md", "") or ""
                entries.append({
                    "path": f"/{tab_slug}/{slugify(card['title'])}.md",
                    "is_dir": False,
                    "size": len(content),
                })
            return LsResult(entries=entries)

        except Exception as e:
            logger.error(f"ls error: {e}")
            return LsResult(error=str(e))

    # -- read ----------------------------------------------------------------

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.aread(file_path, offset, limit))
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, self.aread(file_path, offset, limit)).result()

    async def aread(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        """Read a card's content_md by path."""
        try:
            structure = await self._get_bp_structure()
            tab_slug, card_title, is_dir = parse_bp_path(file_path)

            if tab_slug is None or card_title is None:
                return ReadResult(error=f"'{file_path}' is not a file path. Use ls to list directories.")

            tab = self._find_tab(structure, tab_slug)
            if tab is None:
                return ReadResult(error=f"Tab '{tab_slug}' not found")

            card = self._find_card(tab, card_title)
            if card is None:
                return ReadResult(error=f"File '{file_path}' not found")

            content = card.get("content_md", "") or ""

            # Apply offset/limit on lines
            lines = content.split("\n")
            sliced = lines[offset:offset + limit]
            sliced_content = "\n".join(sliced)

            return ReadResult(file_data={
                "content": sliced_content,
                "encoding": "utf-8",
            })

        except Exception as e:
            logger.error(f"read error: {e}")
            return ReadResult(error=str(e))

    # -- write ---------------------------------------------------------------

    def write(self, file_path: str, content: str) -> WriteResult:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.awrite(file_path, content))
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, self.awrite(file_path, content)).result()

    def _parse_frontmatter(self, content: str) -> tuple:
        """Parse optional YAML frontmatter from content.

        Returns (metadata_dict, actual_content).
        Frontmatter format:
            ---
            layout: half
            ---
            Actual content...
        """
        if not content.startswith("---\n"):
            return {}, content

        parts = content.split("---\n", 2)
        if len(parts) < 3:
            return {}, content

        try:
            # Simple YAML parsing without importing yaml
            meta = {}
            for line in parts[1].strip().split("\n"):
                if ":" in line:
                    key, value = line.split(":", 1)
                    meta[key.strip()] = value.strip()
            return meta, parts[2]
        except Exception:
            return {}, content

    async def awrite(self, file_path: str, content: str) -> WriteResult:
        """Write a new card to a tab. Enforces write guards."""
        # Write guard: must have interacted with user before writing
        if self._hitl_call_count < 1:
            # Trigger BP structure check in case this is a returning user
            await self._get_bp_structure()
            if self._hitl_call_count < 1:
                return WriteResult(
                    error="WRITE BLOCKED: You have not asked the user any questions yet. "
                          "Before writing business plan content, call ask_user_choice to "
                          "gather information about their business first."
                )

        # Write guard: max cards per turn
        if self._cards_written_this_turn >= self._max_cards_per_turn:
            return WriteResult(
                error="WRITE BLOCKED: Maximum cards per turn reached. "
                      "Call ask_user_choice to ask the user what to work on next."
            )

        try:
            # Parse optional frontmatter for layout metadata
            meta, actual_content = self._parse_frontmatter(content)
            layout = meta.get("layout", "full")
            if layout not in ("full", "half", "third"):
                layout = "full"

            structure = await self._get_bp_structure()
            tab_slug, card_title, is_dir = parse_bp_path(file_path)

            if tab_slug is None or card_title is None:
                return WriteResult(error=f"Invalid file path: '{file_path}'. Expected /<tab-slug>/<card-name>.md")

            tab = self._find_tab(structure, tab_slug)
            if tab is None:
                return WriteResult(error=f"Tab '{tab_slug}' not found. Use ls / to see available tabs.")

            # Check if card already exists
            existing = self._find_card(tab, card_title)
            if existing is not None:
                return WriteResult(
                    error=f"Cannot write to {file_path} because it already exists. "
                          f"Read and then make an edit, or write to a new path."
                )

            # Create the card via Neo4j
            new_card_id = await self._neo4j_add_card(
                tab_slug, card_title, actual_content, layout=layout
            )
            # Flag for review. A created card has no baseline, so the whole
            # body renders as added and Undo removes the card entirely.
            from app.services.card_review_service import get_card_review_service

            await get_card_review_service().flag_created(new_card_id)

            self._invalidate_cache()
            self._cards_written_this_turn += 1
            await self._publish_change("card", file_path, "create", {
                "bp_id": self.bp_id, "tab_slug": tab_slug, "title": card_title,
                "review": "unreviewed",
            })
            return WriteResult(path=file_path)

        except Exception as e:
            logger.error(f"write error: {e}")
            return WriteResult(error=str(e))

    # -- edit ----------------------------------------------------------------

    def edit(self, file_path: str, old_string: str, new_string: str,
             replace_all: bool = False) -> EditResult:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.aedit(file_path, old_string, new_string, replace_all))
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(
                asyncio.run,
                self.aedit(file_path, old_string, new_string, replace_all)
            ).result()

    async def aedit(self, file_path: str, old_string: str, new_string: str,
                    replace_all: bool = False) -> EditResult:
        """Edit a card by performing string replacement on its content_md."""
        try:
            structure = await self._get_bp_structure()
            tab_slug, card_title, is_dir = parse_bp_path(file_path)

            if tab_slug is None or card_title is None:
                return EditResult(error=f"Invalid file path: '{file_path}'")

            tab = self._find_tab(structure, tab_slug)
            if tab is None:
                return EditResult(error=f"Tab '{tab_slug}' not found")

            card = self._find_card(tab, card_title)
            if card is None:
                return EditResult(error=f"File '{file_path}' not found")

            content = card.get("content_md", "") or ""

            if old_string == new_string:
                return EditResult(error="old_string and new_string must be different")

            if old_string not in content:
                return EditResult(error=f"old_string not found in '{file_path}'")

            if not replace_all:
                count = content.count(old_string)
                if count > 1:
                    return EditResult(
                        error=f"old_string found {count} times. Use replace_all=True "
                              f"or provide more context to make it unique."
                    )
                new_content = content.replace(old_string, new_string, 1)
                occurrences = 1
            else:
                occurrences = content.count(old_string)
                new_content = content.replace(old_string, new_string)

            # Snapshot BEFORE the write so the change stays reversible, and
            # flag the card for human review. Deliberately best-effort: review
            # bookkeeping must never block the agent from doing its job.
            from app.services.card_review_service import get_card_review_service

            await get_card_review_service().snapshot_and_flag_update(card["id"])

            # Update in Neo4j
            await self._neo4j_update_card(card["id"], new_content)
            self._invalidate_cache()
            await self._publish_change("card", card["id"], "update", {
                "bp_id": self.bp_id, "tab_slug": tab_slug, "title": card_title,
                "review": "unreviewed",
            })
            return EditResult(path=file_path, occurrences=occurrences)

        except Exception as e:
            logger.error(f"edit error: {e}")
            return EditResult(error=str(e))

    # -- grep ----------------------------------------------------------------

    def grep(self, pattern: str, path: Optional[str] = None,
             glob: Optional[str] = None) -> GrepResult:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.agrep(pattern, path, glob))
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, self.agrep(pattern, path, glob)).result()

    async def agrep(self, pattern: str, path: Optional[str] = None,
                    glob: Optional[str] = None) -> GrepResult:
        """Search for a text pattern in card content."""
        try:
            structure = await self._get_bp_structure()
            matches: List[GrepMatch] = []

            for tab in structure["tabs"]:
                if path and not f"/{tab['slug']}/".startswith(path.rstrip("/") + "/") and path != "/":
                    continue

                for card in tab.get("cards", []):
                    content = card.get("content_md", "") or ""
                    file_path = f"/{tab['slug']}/{slugify(card['title'])}.md"

                    if glob and not file_path.endswith(glob.lstrip("*")):
                        continue

                    for i, line in enumerate(content.split("\n"), start=1):
                        if pattern in line:
                            matches.append({
                                "path": file_path,
                                "line": i,
                                "text": line,
                            })

            return GrepResult(matches=matches)

        except Exception as e:
            logger.error(f"grep error: {e}")
            return GrepResult(error=str(e))

    # -- glob ----------------------------------------------------------------

    def glob(self, pattern: str, path: str = "/") -> GlobResult:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.aglob(pattern, path))
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, self.aglob(pattern, path)).result()

    async def aglob(self, pattern: str, path: str = "/") -> GlobResult:
        """Find files matching a glob pattern."""
        import fnmatch

        try:
            structure = await self._get_bp_structure()
            matches: List[FileInfo] = []

            for tab in structure["tabs"]:
                for card in tab.get("cards", []):
                    file_path = f"/{tab['slug']}/{slugify(card['title'])}.md"
                    content = card.get("content_md", "") or ""

                    if fnmatch.fnmatch(file_path, pattern) or fnmatch.fnmatch(file_path.lstrip("/"), pattern):
                        matches.append({
                            "path": file_path,
                            "is_dir": False,
                            "size": len(content),
                        })

            return GlobResult(matches=matches)

        except Exception as e:
            logger.error(f"glob error: {e}")
            return GlobResult(error=str(e))

    # -- Neo4j helpers -------------------------------------------------------

    async def _neo4j_add_card(self, tab_slug: str, title: str, content: str,
                              layout: str = "full") -> str:
        """Add a new card to a tab in Neo4j. Returns the new card's id."""
        import uuid

        # Get card count for order_index
        count_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
              -[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})
              -[:HAS_CARD]->(c:Card)
        RETURN COUNT(c) AS count
        """
        count_result = await neo4j_conn.execute_query(count_query, {
            "bp_id": self.bp_id,
            "tab_slug": tab_slug,
            "platform": PLATFORM,
        })
        order_index = count_result[0]["count"] if count_result else 0

        card_id = str(uuid.uuid4())
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
              -[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})
        CREATE (c:Card {
            id: $card_id,
            platform: $platform,
            title: $title,
            content_md: $content,
            layout: $layout,
            order_index: $order_index,
            created_at: datetime()
        })
        CREATE (t)-[:HAS_CARD {order: $order_index}]->(c)
        RETURN c.id AS card_id
        """
        await neo4j_conn.execute_query(query, {
            "bp_id": self.bp_id,
            "tab_slug": tab_slug,
            "platform": PLATFORM,
            "card_id": card_id,
            "title": title,
            "content": content,
            "layout": layout,
            "order_index": order_index,
        })
        return card_id

    async def _neo4j_update_card(self, card_id: str, content: str) -> None:
        """Update a card's content_md in Neo4j."""
        query = """
        MATCH (c:Card {id: $card_id, platform: $platform})
        SET c.content_md = $content, c.updated_at = datetime()
        RETURN c.id AS id
        """
        await neo4j_conn.execute_query(query, {
            "card_id": card_id,
            "content": content,
            "platform": PLATFORM,
        })
