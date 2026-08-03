"""
Neo4j Agent - Central coordinator for all database operations.

This agent provides:
- Centralized validation before writes
- Automatic lineage tracking (what agent wrote what)
- Event publishing for UI updates via WebSocket
- Versioning support for concurrent modifications
- Retry logic with exponential backoff
"""

from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import logging
import asyncio
import uuid
import json

from app.agents.base import BaseAgent, AgentState
from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)


# Platform identifier for data isolation
PLATFORM = "bp_agent_studio"


class ChangeType(str, Enum):
    """Types of data changes."""
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"


@dataclass
class DataChange:
    """Represents a data change for event publishing."""
    change_type: ChangeType
    entity_type: str  # entrepreneur, business_plan, tab, card, etc.
    entity_id: str
    agent_name: str
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    session_id: Optional[str] = None


@dataclass
class WriteResult:
    """Result of a write operation."""
    success: bool
    entity_id: Optional[str] = None
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    lineage_id: Optional[str] = None


class Neo4jAgent(BaseAgent):
    """
    Central coordinator for all Neo4j database operations.

    All agents should write through this agent to ensure:
    - Validation before writes
    - Automatic lineage tracking
    - Event publishing for UI updates
    - Proper error handling and retries
    """

    name = "neo4j_agent"
    description = "Central coordinator for database operations"

    # Default tab structure
    DEFAULT_TABS = [
        {"name": "Executive Summary", "slug": "executive-summary", "order_index": 0, "icon": "FileText"},
        {"name": "Problem & Solution", "slug": "problem-solution", "order_index": 1, "icon": "Lightbulb"},
        {"name": "Market Analysis", "slug": "market-analysis", "order_index": 2, "icon": "TrendingUp"},
        {"name": "Business Model", "slug": "business-model", "order_index": 3, "icon": "Briefcase"},
        {"name": "Go-to-Market", "slug": "go-to-market", "order_index": 4, "icon": "Rocket"},
        {"name": "Team", "slug": "team", "order_index": 5, "icon": "Users"},
        {"name": "Financials", "slug": "financials", "order_index": 6, "icon": "DollarSign"},
        {"name": "Funding Request", "slug": "funding-request", "order_index": 7, "icon": "Target"},
    ]

    # Section slug mapping
    SLUG_MAP = {
        "executive_summary": "executive-summary",
        "problem_solution": "problem-solution",
        "market_analysis": "market-analysis",
        "business_model": "business-model",
        "go_to_market": "go-to-market",
        "team": "team",
        "financials": "financials",
        "funding_request": "funding-request",
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self._event_handlers: List[Callable[[DataChange], None]] = []
        self._max_retries = config.get("max_retries", 3) if config else 3
        self._retry_delay = config.get("retry_delay", 0.5) if config else 0.5

    def validate_input(self, state: AgentState) -> bool:
        """Always valid - this is an infrastructure agent."""
        return True

    async def process(self, state: AgentState) -> AgentState:
        """Process state - not typically used directly."""
        state["current_step"] = self.name
        state["step_history"] = state.get("step_history", []) + [self.name]
        return state

    def is_available(self) -> bool:
        """Check if Neo4j connection is available."""
        return neo4j_conn.is_connected()

    # Event handling
    def register_event_handler(self, handler: Callable[[DataChange], None]) -> None:
        """Register a handler for data change events."""
        self._event_handlers.append(handler)

    def unregister_event_handler(self, handler: Callable[[DataChange], None]) -> None:
        """Unregister an event handler."""
        if handler in self._event_handlers:
            self._event_handlers.remove(handler)

    async def _publish_event(self, change: DataChange) -> None:
        """Publish a data change event to all handlers."""
        for handler in self._event_handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(change)
                else:
                    handler(change)
            except Exception as e:
                logger.error(f"Event handler error: {e}")

    # Retry logic
    async def _execute_with_retry(
        self,
        operation: Callable,
        *args,
        **kwargs
    ) -> Any:
        """Execute an operation with retry logic."""
        last_error = None

        for attempt in range(self._max_retries):
            try:
                return await operation(*args, **kwargs)
            except Exception as e:
                last_error = e
                logger.warning(f"Attempt {attempt + 1} failed: {e}")

                if attempt < self._max_retries - 1:
                    delay = self._retry_delay * (2 ** attempt)  # Exponential backoff
                    await asyncio.sleep(delay)

        raise last_error

    # Lineage tracking
    async def _track_lineage(
        self,
        entity_type: str,
        entity_id: str,
        agent_name: str,
        action: str,
        input_refs: Optional[List[str]] = None,
        output_refs: Optional[List[str]] = None,
        session_id: Optional[str] = None
    ) -> str:
        """Track agent action for data lineage."""
        lineage_id = str(uuid.uuid4())

        query = """
        CREATE (a:AgentAction {
            id: $lineage_id,
            platform: $platform,
            agent: $agent_name,
            action: $action,
            entity_type: $entity_type,
            entity_id: $entity_id,
            input_refs: $input_refs,
            output_refs: $output_refs,
            session_id: $session_id,
            timestamp: datetime()
        })
        RETURN a.id AS id
        """

        try:
            await neo4j_conn.execute_query(query, {
                "lineage_id": lineage_id,
                "platform": PLATFORM,
                "agent_name": agent_name,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "input_refs": input_refs or [],
                "output_refs": output_refs or [],
                "session_id": session_id
            })
        except Exception as e:
            logger.warning(f"Failed to track lineage: {e}")

        return lineage_id

    # Validation methods
    def _validate_entrepreneur_data(self, data: Dict[str, Any]) -> bool:
        """Validate entrepreneur data before write."""
        if not data.get("name"):
            return False
        return True

    def _validate_bp_data(self, data: Dict[str, Any]) -> bool:
        """Validate business plan data before write."""
        if not data.get("title"):
            return False
        return True

    def _validate_content(self, content: str) -> bool:
        """Validate content before write."""
        if not content or len(content.strip()) == 0:
            return False
        return True

    # -------------------------------------------------------------------------
    # Entrepreneur Operations
    # -------------------------------------------------------------------------

    async def get_all_entrepreneurs(self) -> List[Dict[str, Any]]:
        """Get all entrepreneurs."""
        if not self.is_available():
            return []

        query = """
        MATCH (e:Entrepreneur {platform: $platform})
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan {platform: $platform})
        RETURN e.id AS id,
               e.name AS name,
               e.email AS email,
               e.company AS company,
               e.industry AS industry,
               e.created_at AS created_at,
               COUNT(bp) AS bp_count
        ORDER BY e.created_at DESC
        """
        return await neo4j_conn.execute_query(query, {"platform": PLATFORM})

    async def get_entrepreneur(self, entrepreneur_id: str) -> Optional[Dict[str, Any]]:
        """Get an entrepreneur by ID."""
        if not self.is_available():
            return None

        query = """
        MATCH (e:Entrepreneur {id: $id, platform: $platform})
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan {platform: $platform})
        RETURN e.id AS id,
               e.name AS name,
               e.email AS email,
               e.company AS company,
               e.industry AS industry,
               e.description AS description,
               COALESCE(e.discoverable, true) AS discoverable,
               e.created_at AS created_at,
               COLLECT({
                   id: bp.id,
                   title: bp.title,
                   status: bp.status,
                   visibility: COALESCE(bp.visibility, 'private'),
                   teaser_md: bp.teaser_md,
                   created_at: bp.created_at
               }) AS business_plans
        """
        result = await neo4j_conn.execute_query(query, {"id": entrepreneur_id, "platform": PLATFORM})
        if result:
            data = result[0]
            data["business_plans"] = [bp for bp in data["business_plans"] if bp["id"]]
            return data
        return None

    async def create_entrepreneur(
        self,
        name: str,
        agent_name: str = "user",
        company: Optional[str] = None,
        email: Optional[str] = None,
        industry: Optional[str] = None,
        description: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Create a new entrepreneur with validation and lineage tracking."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        # Validate
        if not self._validate_entrepreneur_data({"name": name}):
            return WriteResult(success=False, message="Invalid entrepreneur data: name is required")

        entrepreneur_id = str(uuid.uuid4())

        async def _create():
            query = """
            CREATE (e:Entrepreneur {
                id: $id,
                platform: $platform,
                name: $name,
                company: $company,
                email: $email,
                industry: $industry,
                description: $description,
                created_at: datetime(),
                updated_at: datetime()
            })
            RETURN e.id AS id, e.name AS name, e.company AS company
            """
            return await neo4j_conn.execute_query(query, {
                "id": entrepreneur_id,
                "platform": PLATFORM,
                "name": name,
                "company": company,
                "email": email,
                "industry": industry,
                "description": description,
            })

        try:
            result = await self._execute_with_retry(_create)

            if result:
                # Track lineage
                lineage_id = await self._track_lineage(
                    entity_type="entrepreneur",
                    entity_id=entrepreneur_id,
                    agent_name=agent_name,
                    action="create",
                    session_id=session_id
                )

                # Publish event
                await self._publish_event(DataChange(
                    change_type=ChangeType.CREATE,
                    entity_type="entrepreneur",
                    entity_id=entrepreneur_id,
                    agent_name=agent_name,
                    data=result[0],
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=entrepreneur_id,
                    message="Entrepreneur created successfully",
                    data=result[0],
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Failed to create entrepreneur")

        except Exception as e:
            logger.error(f"Failed to create entrepreneur: {e}")
            return WriteResult(success=False, message=str(e))

    async def update_entrepreneur(
        self,
        entrepreneur_id: str,
        agent_name: str = "user",
        session_id: Optional[str] = None,
        **kwargs
    ) -> WriteResult:
        """Update an entrepreneur with validation and lineage tracking."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        # Build update query
        set_clauses = ["e.updated_at = datetime()"]
        params = {"id": entrepreneur_id, "platform": PLATFORM}

        for key, value in kwargs.items():
            if value is not None:
                set_clauses.append(f"e.{key} = ${key}")
                params[key] = value

        async def _update():
            query = f"""
            MATCH (e:Entrepreneur {{id: $id, platform: $platform}})
            SET {', '.join(set_clauses)}
            RETURN e.id AS id, e.name AS name
            """
            return await neo4j_conn.execute_query(query, params)

        try:
            result = await self._execute_with_retry(_update)

            if result:
                # Track lineage
                lineage_id = await self._track_lineage(
                    entity_type="entrepreneur",
                    entity_id=entrepreneur_id,
                    agent_name=agent_name,
                    action="update",
                    session_id=session_id
                )

                # Publish event
                await self._publish_event(DataChange(
                    change_type=ChangeType.UPDATE,
                    entity_type="entrepreneur",
                    entity_id=entrepreneur_id,
                    agent_name=agent_name,
                    data=kwargs,
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=entrepreneur_id,
                    message="Entrepreneur updated successfully",
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Entrepreneur not found")

        except Exception as e:
            logger.error(f"Failed to update entrepreneur: {e}")
            return WriteResult(success=False, message=str(e))

    async def delete_entrepreneur(
        self,
        entrepreneur_id: str,
        agent_name: str = "user",
        session_id: Optional[str] = None,
    ) -> WriteResult:
        """Delete an entrepreneur and cascade-delete all their BPs and owned data."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        try:
            bp_query = """
            MATCH (e:Entrepreneur {id: $id, platform: $platform})-[:HAS_BP]->(bp:BusinessPlan)
            RETURN bp.id AS id
            """
            bp_rows = await neo4j_conn.execute_query(
                bp_query, {"id": entrepreneur_id, "platform": PLATFORM}
            )
            for row in bp_rows or []:
                await self.delete_business_plan(
                    row["id"], agent_name=agent_name, session_id=session_id
                )

            async def _delete():
                query = """
                MATCH (e:Entrepreneur {id: $id, platform: $platform})
                OPTIONAL MATCH (e)-[:HAS_CONVERSATION]->(conv:Conversation)
                OPTIONAL MATCH (conv)-[:HAS_MESSAGE]->(msg:Message)
                DETACH DELETE e, conv, msg
                RETURN true AS deleted
                """
                return await neo4j_conn.execute_query(
                    query, {"id": entrepreneur_id, "platform": PLATFORM}
                )

            await self._execute_with_retry(_delete)

            await self._track_lineage(
                entity_type="entrepreneur",
                entity_id=entrepreneur_id,
                agent_name=agent_name,
                action="delete",
                session_id=session_id,
            )
            await self._publish_event(DataChange(
                change_type=ChangeType.DELETE,
                entity_type="entrepreneur",
                entity_id=entrepreneur_id,
                agent_name=agent_name,
                session_id=session_id,
            ))

            return WriteResult(
                success=True,
                entity_id=entrepreneur_id,
                message="Entrepreneur deleted successfully",
            )
        except Exception as e:
            logger.error(f"Failed to delete entrepreneur: {e}")
            return WriteResult(success=False, message=str(e))

    # -------------------------------------------------------------------------
    # Business Plan Operations
    # -------------------------------------------------------------------------

    async def get_business_plan(self, bp_id: str) -> Optional[Dict[str, Any]]:
        """Get a business plan by ID."""
        if not self.is_available():
            return None

        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
               COALESCE(bp.visibility, 'private') AS visibility,
               bp.teaser_md AS teaser_md,
               bp.created_at AS created_at,
               bp.updated_at AS updated_at,
               e.id AS entrepreneur_id,
               e.name AS entrepreneur_name,
               e.company AS company
        """
        result = await neo4j_conn.execute_query(query, {"bp_id": bp_id, "platform": PLATFORM})
        return result[0] if result else None

    async def create_business_plan(
        self,
        entrepreneur_id: str,
        title: str,
        agent_name: str = "user",
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Create a new business plan with validation and lineage tracking."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        # Validate
        if not self._validate_bp_data({"title": title}):
            return WriteResult(success=False, message="Invalid BP data: title is required")

        bp_id = str(uuid.uuid4())

        async def _create():
            # New BPs default to `private` visibility — only the entrepreneur
            # sees them until they explicitly opt into followship/public.
            # See `app/services/visibility_service.py`.
            query = """
            MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
            CREATE (bp:BusinessPlan {
                id: $bp_id,
                platform: $platform,
                title: $title,
                status: 'draft',
                visibility: 'private',
                created_at: datetime(),
                updated_at: datetime()
            })
            CREATE (e)-[:HAS_BP]->(bp)
            RETURN bp.id AS id, bp.title AS title, bp.status AS status,
                   bp.visibility AS visibility
            """
            return await neo4j_conn.execute_query(query, {
                "entrepreneur_id": entrepreneur_id,
                "platform": PLATFORM,
                "bp_id": bp_id,
                "title": title,
            })

        try:
            result = await self._execute_with_retry(_create)

            if result:
                # Create default tabs
                await self._create_default_tabs(bp_id)

                # Track lineage
                lineage_id = await self._track_lineage(
                    entity_type="business_plan",
                    entity_id=bp_id,
                    agent_name=agent_name,
                    action="create",
                    input_refs=[entrepreneur_id],
                    session_id=session_id
                )

                # Publish event
                await self._publish_event(DataChange(
                    change_type=ChangeType.CREATE,
                    entity_type="business_plan",
                    entity_id=bp_id,
                    agent_name=agent_name,
                    data=result[0],
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=bp_id,
                    message="Business plan created successfully",
                    data=result[0],
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Failed to create business plan")

        except Exception as e:
            logger.error(f"Failed to create business plan: {e}")
            return WriteResult(success=False, message=str(e))

    async def duplicate_business_plan(
        self,
        entrepreneur_id: str,
        source_bp_id: str,
        new_title: Optional[str] = None,
        agent_name: str = "user",
        session_id: Optional[str] = None,
    ) -> WriteResult:
        """Duplicate an existing business plan with all its tabs and cards.

        Does NOT duplicate: conversations, data room, session data, lineage.
        """
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        source = await self.get_bp_structure(source_bp_id)
        if not source:
            return WriteResult(success=False, message="Source business plan not found")

        title = new_title or f"{source.get('title', 'Business Plan')} (copy)"
        create_result = await self.create_business_plan(
            entrepreneur_id=entrepreneur_id,
            title=title,
            agent_name=agent_name,
            session_id=session_id,
        )
        if not create_result.success or not create_result.entity_id:
            return create_result

        new_bp_id = create_result.entity_id

        for tab in source.get("tabs", []):
            tab_slug = tab.get("slug")
            if not tab_slug:
                continue
            for card in tab.get("cards", []):
                card_title = card.get("title") or "Untitled"
                card_content = card.get("content_md") or ""
                if not card_content.strip():
                    continue
                await self.add_card_to_tab(
                    bp_id=new_bp_id,
                    tab_slug=tab_slug,
                    title=card_title,
                    content=card_content,
                    agent_name=agent_name,
                    session_id=session_id,
                )

        return WriteResult(
            success=True,
            entity_id=new_bp_id,
            message="Business plan duplicated",
            data={"id": new_bp_id, "title": title, "status": "draft"},
        )

    async def _create_default_tabs(self, bp_id: str) -> None:
        """Create default tabs for a business plan."""
        for tab in self.DEFAULT_TABS:
            tab_id = str(uuid.uuid4())
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            CREATE (t:Tab {
                id: $tab_id,
                platform: $platform,
                name: $name,
                slug: $slug,
                order_index: $order_index,
                icon: $icon,
                created_at: datetime()
            })
            CREATE (bp)-[:HAS_TAB {order: $order_index}]->(t)
            """
            await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "tab_id": tab_id,
                **tab,
            })

    async def get_bp_structure(self, bp_id: str) -> Optional[Dict[str, Any]]:
        """Get the full structure of a business plan."""
        if not self.is_available():
            return None

        # Get BP with entrepreneur info
        bp_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
               COALESCE(bp.visibility, 'private') AS visibility,
               bp.teaser_md AS teaser_md,
               e.id AS entrepreneur_id,
               e.name AS entrepreneur_name,
               e.company AS company
        """
        bp_result = await neo4j_conn.execute_query(bp_query, {"bp_id": bp_id, "platform": PLATFORM})
        if not bp_result:
            return None

        bp_data = bp_result[0]

        # Get tabs with cards
        tabs_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {platform: $platform})
        OPTIONAL MATCH (t)-[:HAS_CARD]->(c:Card)
        RETURN t.id AS tab_id,
               t.name AS tab_name,
               t.slug AS tab_slug,
               t.order_index AS tab_order,
               t.icon AS tab_icon,
               COLLECT({
                   id: c.id,
                   title: c.title,
                   content_md: c.content_md,
                   layout: COALESCE(c.layout, 'full'),
                   order_index: c.order_index,
                   review_state: c.review_state,
                   review_kind: c.review_kind
               }) AS cards
        ORDER BY t.order_index
        """
        tabs_result = await neo4j_conn.execute_query(tabs_query, {"bp_id": bp_id, "platform": PLATFORM})

        tabs = []
        for row in tabs_result:
            cards = [c for c in row["cards"] if c["id"]]
            cards.sort(key=lambda x: x["order_index"] or 0)
            tabs.append({
                "id": row["tab_id"],
                "name": row["tab_name"],
                "slug": row["tab_slug"],
                "order_index": row["tab_order"],
                "icon": row["tab_icon"],
                "cards": cards,
            })

        return {**bp_data, "tabs": tabs}

    async def update_bp_section(
        self,
        bp_id: str,
        section_slug: str,
        content: str,
        agent_name: str = "user",
        title: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Update or create a card in a specific section."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        # Validate content
        if not self._validate_content(content):
            return WriteResult(success=False, message="Invalid content: content cannot be empty")

        # Map section name to tab slug
        tab_slug = self.SLUG_MAP.get(section_slug, section_slug)
        card_id = str(uuid.uuid4())
        tab_id = str(uuid.uuid4())

        # Look up tab metadata from DEFAULT_TABS for auto-creation
        tab_meta = next(
            (t for t in self.DEFAULT_TABS if t["slug"] == tab_slug),
            {"name": tab_slug.replace("-", " ").title(), "order_index": 99, "icon": "FileText"},
        )

        async def _update():
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            MERGE (bp)-[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})
            ON CREATE SET t.id = $tab_id,
                          t.name = $tab_name,
                          t.order_index = $tab_order,
                          t.icon = $tab_icon,
                          t.created_at = datetime()
            WITH t
            MERGE (t)-[:HAS_CARD]->(c:Card {title: $title, platform: $platform})
            ON CREATE SET c.id = $card_id,
                          c.content_md = $content,
                          c.order_index = 0,
                          c.created_at = datetime()
            ON MATCH SET c.content_md = $content,
                         c.updated_at = datetime()
            RETURN c.id AS card_id, c.title AS title
            """
            return await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "tab_slug": tab_slug,
                "tab_id": tab_id,
                "tab_name": tab_meta["name"],
                "tab_order": tab_meta["order_index"],
                "tab_icon": tab_meta.get("icon", "FileText"),
                "title": title or tab_slug.replace("-", " ").title(),
                "content": content,
                "card_id": card_id,
            })

        try:
            result = await self._execute_with_retry(_update)

            if result:
                actual_card_id = result[0].get("card_id", card_id)

                # Track lineage
                lineage_id = await self._track_lineage(
                    entity_type="card",
                    entity_id=actual_card_id,
                    agent_name=agent_name,
                    action="update_section",
                    input_refs=[bp_id],
                    session_id=session_id
                )

                # Publish event
                await self._publish_event(DataChange(
                    change_type=ChangeType.UPDATE,
                    entity_type="card",
                    entity_id=actual_card_id,
                    agent_name=agent_name,
                    data={
                        "bp_id": bp_id,
                        "section": section_slug,
                        "content_preview": content[:100] + "..." if len(content) > 100 else content
                    },
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=actual_card_id,
                    message=f"Section {section_slug} updated successfully",
                    data=result[0],
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Failed to update section")

        except Exception as e:
            logger.error(f"Failed to update section: {e}")
            return WriteResult(success=False, message=str(e))

    async def add_card_to_tab(
        self,
        bp_id: str,
        tab_slug: str,
        title: str,
        content: str,
        agent_name: str = "user",
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Add a new card to a tab."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        if not self._validate_content(content):
            return WriteResult(success=False, message="Invalid content")

        card_id = str(uuid.uuid4())

        async def _add_card():
            # Get current max order
            count_query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})-[:HAS_CARD]->(c:Card)
            RETURN COUNT(c) AS count
            """
            count_result = await neo4j_conn.execute_query(count_query, {
                "bp_id": bp_id,
                "tab_slug": tab_slug,
                "platform": PLATFORM
            })
            order_index = count_result[0]["count"] if count_result else 0

            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})
            CREATE (c:Card {
                id: $card_id,
                platform: $platform,
                title: $title,
                content_md: $content,
                order_index: $order_index,
                created_at: datetime()
            })
            CREATE (t)-[:HAS_CARD {order: $order_index}]->(c)
            RETURN c.id AS card_id, c.title AS title
            """
            return await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "tab_slug": tab_slug,
                "card_id": card_id,
                "title": title,
                "content": content,
                "order_index": order_index,
            })

        try:
            result = await self._execute_with_retry(_add_card)

            if result:
                # Track lineage
                lineage_id = await self._track_lineage(
                    entity_type="card",
                    entity_id=card_id,
                    agent_name=agent_name,
                    action="create",
                    input_refs=[bp_id],
                    session_id=session_id
                )

                # Publish event
                await self._publish_event(DataChange(
                    change_type=ChangeType.CREATE,
                    entity_type="card",
                    entity_id=card_id,
                    agent_name=agent_name,
                    data=result[0],
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=card_id,
                    message="Card added successfully",
                    data=result[0],
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Failed to add card")

        except Exception as e:
            logger.error(f"Failed to add card: {e}")
            return WriteResult(success=False, message=str(e))

    async def update_card(
        self,
        card_id: str,
        agent_name: str = "user",
        content: Optional[str] = None,
        title: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Update a card's content and/or title."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        set_clauses = ["c.updated_at = datetime()"]
        params = {"card_id": card_id, "platform": PLATFORM}

        if content is not None:
            set_clauses.append("c.content_md = $content")
            params["content"] = content
        if title is not None:
            set_clauses.append("c.title = $title")
            params["title"] = title

        if len(set_clauses) == 1:
            return WriteResult(success=False, message="No fields to update")

        async def _snapshot():
            """Snapshot the current card state as a CardVersion before overwriting."""
            version_id = str(uuid.uuid4())
            snap_query = """
            MATCH (c:Card {id: $card_id, platform: $platform})
            CREATE (v:CardVersion {
                id: $version_id,
                platform: $platform,
                title: c.title,
                content_md: c.content_md,
                snapshotted_at: datetime(),
                agent_name: $agent_name
            })
            CREATE (c)-[:HAS_VERSION]->(v)
            WITH c
            MATCH (c)-[:HAS_VERSION]->(old:CardVersion)
            WITH c, old ORDER BY old.snapshotted_at DESC SKIP 20
            DETACH DELETE old
            """
            await neo4j_conn.execute_query(snap_query, {
                "card_id": card_id,
                "platform": PLATFORM,
                "version_id": version_id,
                "agent_name": agent_name,
            })

        async def _update():
            query = f"""
            MATCH (c:Card {{id: $card_id, platform: $platform}})
            SET {', '.join(set_clauses)}
            RETURN c.id AS id, c.title AS title
            """
            return await neo4j_conn.execute_query(query, params)

        try:
            try:
                await self._execute_with_retry(_snapshot)
            except Exception as snap_err:
                logger.warning(f"Card version snapshot failed for {card_id}: {snap_err}")

            result = await self._execute_with_retry(_update)

            if result:
                lineage_id = await self._track_lineage(
                    entity_type="card",
                    entity_id=card_id,
                    agent_name=agent_name,
                    action="update",
                    session_id=session_id
                )

                await self._publish_event(DataChange(
                    change_type=ChangeType.UPDATE,
                    entity_type="card",
                    entity_id=card_id,
                    agent_name=agent_name,
                    data={"content": content is not None, "title": title is not None},
                    session_id=session_id
                ))

                return WriteResult(
                    success=True,
                    entity_id=card_id,
                    message="Card updated successfully",
                    data=result[0],
                    lineage_id=lineage_id
                )

            return WriteResult(success=False, message="Card not found")

        except Exception as e:
            logger.error(f"Failed to update card: {e}")
            return WriteResult(success=False, message=str(e))

    async def list_card_versions(self, card_id: str) -> list:
        """List historical versions of a card (newest first)."""
        if not self.is_available():
            return []

        query = """
        MATCH (c:Card {id: $card_id, platform: $platform})-[:HAS_VERSION]->(v:CardVersion)
        RETURN v.id AS id,
               v.title AS title,
               v.content_md AS content_md,
               toString(v.snapshotted_at) AS snapshotted_at,
               v.agent_name AS agent_name
        ORDER BY v.snapshotted_at DESC
        LIMIT 50
        """
        return await neo4j_conn.execute_query(
            query, {"card_id": card_id, "platform": PLATFORM}
        )

    async def restore_card_version(
        self,
        card_id: str,
        version_id: str,
        agent_name: str = "user",
        session_id: Optional[str] = None,
    ) -> WriteResult:
        """Restore a card to a previous version. Creates a new snapshot of the current state first."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        version_query = """
        MATCH (c:Card {id: $card_id, platform: $platform})-[:HAS_VERSION]->(v:CardVersion {id: $version_id})
        RETURN v.title AS title, v.content_md AS content_md
        """
        rows = await neo4j_conn.execute_query(
            version_query,
            {"card_id": card_id, "version_id": version_id, "platform": PLATFORM},
        )
        if not rows:
            return WriteResult(success=False, message="Version not found")

        return await self.update_card(
            card_id=card_id,
            title=rows[0]["title"],
            content=rows[0]["content_md"],
            agent_name=agent_name,
            session_id=session_id,
        )

    async def update_business_plan(
        self,
        bp_id: str,
        title: Optional[str] = None,
        teaser_md: Optional[str] = None,
        agent_name: str = "user",
        session_id: Optional[str] = None,
    ) -> WriteResult:
        """Update a business plan's title or teaser."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        set_clauses = ["bp.updated_at = datetime()"]
        params = {"bp_id": bp_id, "platform": PLATFORM}
        if title is not None:
            set_clauses.append("bp.title = $title")
            params["title"] = title
        if teaser_md is not None:
            # Empty string clears the teaser; non-empty stores it as-is.
            set_clauses.append("bp.teaser_md = $teaser_md")
            params["teaser_md"] = teaser_md.strip() or None

        if len(set_clauses) == 1:
            return WriteResult(success=False, message="No fields to update")

        async def _update():
            query = f"""
            MATCH (bp:BusinessPlan {{id: $bp_id, platform: $platform}})
            SET {', '.join(set_clauses)}
            RETURN bp.id AS id, bp.title AS title
            """
            return await neo4j_conn.execute_query(query, params)

        try:
            result = await self._execute_with_retry(_update)
            if not result:
                return WriteResult(success=False, message="Business plan not found")

            await self._track_lineage(
                entity_type="business_plan",
                entity_id=bp_id,
                agent_name=agent_name,
                action="update",
                session_id=session_id,
            )
            await self._publish_event(DataChange(
                change_type=ChangeType.UPDATE,
                entity_type="business_plan",
                entity_id=bp_id,
                agent_name=agent_name,
                session_id=session_id,
            ))
            return WriteResult(
                success=True,
                entity_id=bp_id,
                message="Business plan updated",
                data=result[0],
            )
        except Exception as e:
            logger.error(f"Failed to update business plan: {e}")
            return WriteResult(success=False, message=str(e))

    async def set_last_export(
        self,
        bp_id: str,
        folder_path: str,
        exported_at=None,
    ) -> WriteResult:
        """Record the timestamp + Data Room folder of the most recent successful export.

        Frontend reads this to render a "last exported · up to date / stale" badge.
        """
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        from datetime import datetime, timezone
        ts_iso = (exported_at or datetime.now(timezone.utc)).isoformat()

        async def _update():
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            SET bp.last_export_at = $ts_iso,
                bp.last_export_folder = $folder_path
            RETURN bp.id AS id
            """
            return await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "ts_iso": ts_iso,
                "folder_path": folder_path,
            })

        try:
            result = await self._execute_with_retry(_update)
            if not result:
                return WriteResult(success=False, message="Business plan not found")
            return WriteResult(
                success=True,
                entity_id=bp_id,
                message="Last export recorded",
                data={"last_export_at": ts_iso, "last_export_folder": folder_path},
            )
        except Exception as e:
            logger.error(f"Failed to set last_export for {bp_id}: {e}")
            return WriteResult(success=False, message=str(e))

    async def get_last_export(self, bp_id: str) -> Optional[Dict[str, Any]]:
        """Fetch `{last_export_at, last_export_folder, updated_at}` for the stale-indicator."""
        if not self.is_available():
            return None

        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        RETURN bp.last_export_at AS last_export_at,
               bp.last_export_folder AS last_export_folder,
               toString(bp.updated_at) AS updated_at
        """
        rows = await neo4j_conn.execute_query(
            query, {"bp_id": bp_id, "platform": PLATFORM},
        )
        if not rows:
            return None
        r = rows[0]
        return {
            "last_export_at": r.get("last_export_at"),
            "last_export_folder": r.get("last_export_folder"),
            "updated_at": r.get("updated_at"),
        }

    async def delete_business_plan(
        self,
        bp_id: str,
        agent_name: str = "user",
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Delete a business plan and all owned data (tabs, cards, conversations, data room)."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        async def _delete():
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            OPTIONAL MATCH (bp)-[:HAS_TAB]->(t:Tab)
            OPTIONAL MATCH (t)-[:HAS_CARD]->(c:Card)
            OPTIONAL MATCH (bp)-[:HAS_SESSION_DATA]->(d:SessionData)
            OPTIONAL MATCH (bp)-[:HAS_CONVERSATION]->(conv:Conversation)
            OPTIONAL MATCH (conv)-[:HAS_MESSAGE]->(msg:Message)
            OPTIONAL MATCH (dr:DataRoom {business_plan_id: $bp_id, platform: $platform})
            OPTIONAL MATCH (dr)-[:CONTAINS*0..]->(drnode)
            DETACH DELETE bp, t, c, d, conv, msg, dr, drnode
            RETURN true AS deleted
            """
            return await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM
            })

        try:
            await self._execute_with_retry(_delete)

            try:
                import shutil
                import os
                from app.services.data_room_service import DATA_ROOM_ROOT
                bp_dir = os.path.join(DATA_ROOM_ROOT, bp_id)
                if os.path.exists(bp_dir):
                    shutil.rmtree(bp_dir)
            except Exception as fs_err:
                logger.warning(f"Data room filesystem cleanup failed for bp {bp_id}: {fs_err}")

            await self._track_lineage(
                entity_type="business_plan",
                entity_id=bp_id,
                agent_name=agent_name,
                action="delete",
                session_id=session_id
            )

            await self._publish_event(DataChange(
                change_type=ChangeType.DELETE,
                entity_type="business_plan",
                entity_id=bp_id,
                agent_name=agent_name,
                session_id=session_id
            ))

            return WriteResult(
                success=True,
                entity_id=bp_id,
                message="Business plan deleted successfully"
            )

        except Exception as e:
            logger.error(f"Failed to delete business plan: {e}")
            return WriteResult(success=False, message=str(e))

    async def delete_card(
        self,
        card_id: str,
        agent_name: str = "user",
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Delete a card."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        async def _delete():
            query = """
            MATCH (c:Card {id: $card_id, platform: $platform})
            DETACH DELETE c
            RETURN true AS deleted
            """
            return await neo4j_conn.execute_query(query, {"card_id": card_id, "platform": PLATFORM})

        try:
            result = await self._execute_with_retry(_delete)

            # Track lineage
            await self._track_lineage(
                entity_type="card",
                entity_id=card_id,
                agent_name=agent_name,
                action="delete",
                session_id=session_id
            )

            # Publish event
            await self._publish_event(DataChange(
                change_type=ChangeType.DELETE,
                entity_type="card",
                entity_id=card_id,
                agent_name=agent_name,
                session_id=session_id
            ))

            return WriteResult(
                success=True,
                entity_id=card_id,
                message="Card deleted successfully"
            )

        except Exception as e:
            logger.error(f"Failed to delete card: {e}")
            return WriteResult(success=False, message=str(e))

    # -------------------------------------------------------------------------
    # Session Data Operations (for workflow state)
    # -------------------------------------------------------------------------

    async def save_session_data(
        self,
        bp_id: str,
        data_type: str,
        data: Dict[str, Any],
        agent_name: str = "system",
        session_id: Optional[str] = None
    ) -> WriteResult:
        """Save session/workflow data to Neo4j."""
        if not self.is_available():
            return WriteResult(success=False, message="Database not available")

        node_id = str(uuid.uuid4())

        async def _save():
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            CREATE (d:SessionData {
                id: $node_id,
                platform: $platform,
                data_type: $data_type,
                data_json: $data_json,
                created_at: datetime()
            })
            CREATE (bp)-[:HAS_SESSION_DATA]->(d)
            RETURN d.id AS id
            """
            return await neo4j_conn.execute_query(query, {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "node_id": node_id,
                "data_type": data_type,
                "data_json": json.dumps(data)
            })

        try:
            result = await self._execute_with_retry(_save)

            if result:
                await self._track_lineage(
                    entity_type="session_data",
                    entity_id=node_id,
                    agent_name=agent_name,
                    action="save",
                    input_refs=[bp_id],
                    session_id=session_id
                )

                return WriteResult(
                    success=True,
                    entity_id=node_id,
                    message=f"{data_type} data saved successfully"
                )

            return WriteResult(success=False, message="Failed to save session data")

        except Exception as e:
            logger.error(f"Failed to save session data: {e}")
            return WriteResult(success=False, message=str(e))

    async def get_session_data(
        self,
        bp_id: str,
        data_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Get session data for a business plan."""
        if not self.is_available():
            return []

        if data_type:
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_SESSION_DATA]->(d:SessionData {data_type: $data_type})
            RETURN d.id AS id, d.data_type AS data_type, d.data_json AS data_json, d.created_at AS created_at
            ORDER BY d.created_at DESC
            """
            params = {"bp_id": bp_id, "platform": PLATFORM, "data_type": data_type}
        else:
            query = """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_SESSION_DATA]->(d:SessionData)
            RETURN d.id AS id, d.data_type AS data_type, d.data_json AS data_json, d.created_at AS created_at
            ORDER BY d.created_at DESC
            """
            params = {"bp_id": bp_id, "platform": PLATFORM}

        result = await neo4j_conn.execute_query(query, params)

        # Parse JSON data
        for item in result:
            if item.get("data_json"):
                try:
                    item["data"] = json.loads(item["data_json"])
                except json.JSONDecodeError:
                    item["data"] = {}
                del item["data_json"]

        return result

    # -------------------------------------------------------------------------
    # Lineage Query Operations
    # -------------------------------------------------------------------------

    async def get_lineage_for_entity(
        self,
        entity_type: str,
        entity_id: str
    ) -> List[Dict[str, Any]]:
        """Get lineage history for an entity."""
        if not self.is_available():
            return []

        query = """
        MATCH (a:AgentAction {platform: $platform, entity_type: $entity_type, entity_id: $entity_id})
        RETURN a.id AS id,
               a.agent AS agent,
               a.action AS action,
               a.input_refs AS input_refs,
               a.output_refs AS output_refs,
               a.timestamp AS timestamp
        ORDER BY a.timestamp DESC
        """
        return await neo4j_conn.execute_query(query, {
            "platform": PLATFORM,
            "entity_type": entity_type,
            "entity_id": entity_id
        })


# Singleton instance
_neo4j_agent: Optional[Neo4jAgent] = None


def create_neo4j_agent(config: Optional[Dict[str, Any]] = None) -> Neo4jAgent:
    """Create or get the Neo4jAgent instance."""
    global _neo4j_agent
    if _neo4j_agent is None:
        _neo4j_agent = Neo4jAgent(config)
    return _neo4j_agent


def get_neo4j_agent() -> Neo4jAgent:
    """Get the Neo4jAgent instance."""
    return create_neo4j_agent()


# Singleton for backwards compatibility
neo4j_agent = create_neo4j_agent()
