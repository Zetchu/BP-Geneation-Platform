"""
Entrepreneur Service - Neo4j operations for entrepreneurs and business plans.

This service handles all data operations for:
- Entrepreneur profiles
- Business plan creation and updates
- Content sections (tabs, cards)
"""

from typing import Optional, Dict, Any, List
from datetime import datetime
import uuid
import logging

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

# Platform identifier for data isolation
PLATFORM = "bp_agent_studio"


# Default tab structure for business plans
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


class EntrepreneurService:
    """Service for managing entrepreneurs and their business plans in Neo4j."""

    def is_available(self) -> bool:
        """Check if Neo4j is connected."""
        return neo4j_conn.is_connected()

    # -------------------------------------------------------------------------
    # Entrepreneur Operations
    # -------------------------------------------------------------------------

    async def get_all_entrepreneurs(self) -> List[Dict[str, Any]]:
        """Get all entrepreneurs."""
        if not neo4j_conn.is_connected():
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
        """Get an entrepreneur by ID with their business plans."""
        if not neo4j_conn.is_connected():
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
            # Filter out null business plans
            data["business_plans"] = [bp for bp in data["business_plans"] if bp["id"]]
            return data
        return None

    async def create_entrepreneur(
        self,
        name: str,
        company: Optional[str] = None,
        email: Optional[str] = None,
        industry: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Create a new entrepreneur."""
        if not neo4j_conn.is_connected():
            return None

        entrepreneur_id = str(uuid.uuid4())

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
        RETURN e.id AS id,
               e.name AS name,
               e.company AS company,
               e.email AS email,
               e.industry AS industry,
               e.created_at AS created_at
        """
        result = await neo4j_conn.execute_query(
            query,
            {
                "id": entrepreneur_id,
                "platform": PLATFORM,
                "name": name,
                "company": company,
                "email": email,
                "industry": industry,
                "description": description,
            }
        )
        return result[0] if result else None

    async def list_discoverable(
        self,
        viewer_investor_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """List entrepreneurs marked discoverable, with reduced info.

        Returned fields per row: id, name, company, industry, description,
        bp_count (all visibility tiers), public_bp_count, follow_status
        (when viewer_investor_id given).
        """
        if not neo4j_conn.is_connected():
            return []
        params: Dict[str, Any] = {
            "platform": PLATFORM,
            "limit": limit,
            "offset": offset,
        }
        viewer_clause = ""
        if viewer_investor_id:
            params["investor_id"] = viewer_investor_id
            viewer_clause = """
            OPTIONAL MATCH (i:Investor {id: $investor_id, platform: $platform})
                          -[r:CAN_VIEW]->(e)
            """
        # The feed must only surface entrepreneurs that are actually
        # reachable people. Orphan profiles (created directly against the
        # graph, never bound to a login) have no owner, no plans and no way
        # to accept a follow request — an investor browsing them is looking
        # at dead rows. Requiring a linked User is the identity test; it does
        # NOT hide a legitimate new signup who simply hasn't written a plan
        # yet, since signup always creates the User -> profile edge.
        query = f"""
        MATCH (e:Entrepreneur {{platform: $platform}})
        WHERE COALESCE(e.discoverable, true) = true
          AND EXISTS {{ MATCH (:User)-[:HAS_PROFILE]->(e) }}
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan {{platform: $platform}})
        WITH e, bp
        WITH e,
             COUNT(DISTINCT bp) AS bp_count,
             COUNT(DISTINCT CASE WHEN bp.visibility = 'public' THEN bp END) AS public_bp_count
        {viewer_clause}
        RETURN e.id AS id,
               e.name AS name,
               e.company AS company,
               e.industry AS industry,
               e.description AS description,
               bp_count,
               public_bp_count,
               { 'r.status' if viewer_investor_id else "null" } AS follow_status
        ORDER BY e.created_at DESC
        SKIP $offset LIMIT $limit
        """
        return await neo4j_conn.execute_query(query, params)

    async def get_public_profile(
        self,
        entrepreneur_id: str,
        viewer_investor_id: Optional[str] = None,
        viewer_role: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Investor/admin-side view of an entrepreneur.

        Returns: profile metadata + per-BP visibility-aware preview.

        Each BP entry has `can_open` (full read access via existing investor
        BP read endpoint) and `locked_reason` ('private' / 'followship_no_follow' / null).
        Admin always has `can_open = true`.
        """
        if not neo4j_conn.is_connected():
            return None
        params: Dict[str, Any] = {
            "platform": PLATFORM,
            "id": entrepreneur_id,
        }
        viewer_join = ""
        if viewer_investor_id:
            params["investor_id"] = viewer_investor_id
            viewer_join = """
            OPTIONAL MATCH (i:Investor {id: $investor_id, platform: $platform})
                          -[fr:CAN_VIEW {status: 'active'}]->(e)
            OPTIONAL MATCH (i)-[any_fr:CAN_VIEW]->(e)
            """
        query = f"""
        MATCH (e:Entrepreneur {{id: $id, platform: $platform}})
        {viewer_join}
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan {{platform: $platform}})
        OPTIONAL MATCH (bp)-[:TAGGED]->(t:Tag)
        WITH e, fr, any_fr, bp, COLLECT(DISTINCT {{namespace: t.namespace, value: t.value}}) AS tags
        WITH e, fr, any_fr, COLLECT(DISTINCT
            CASE WHEN bp IS NULL THEN NULL ELSE {{
                id: bp.id,
                title: bp.title,
                teaser_md: bp.teaser_md,
                visibility: COALESCE(bp.visibility, 'private'),
                tags: tags,
                updated_at: toString(bp.updated_at)
            }} END
        ) AS bps
        RETURN e.id AS id,
               e.name AS name,
               e.company AS company,
               e.industry AS industry,
               e.description AS description,
               COALESCE(e.discoverable, true) AS discoverable,
               { 'fr.status' if viewer_investor_id else "null" } AS active_follow_status,
               { 'any_fr.status' if viewer_investor_id else "null" } AS any_follow_status,
               bps
        """ if viewer_investor_id else f"""
        MATCH (e:Entrepreneur {{id: $id, platform: $platform}})
        OPTIONAL MATCH (e)-[:HAS_BP]->(bp:BusinessPlan {{platform: $platform}})
        OPTIONAL MATCH (bp)-[:TAGGED]->(t:Tag)
        WITH e, bp, COLLECT(DISTINCT {{namespace: t.namespace, value: t.value}}) AS tags
        WITH e, COLLECT(DISTINCT
            CASE WHEN bp IS NULL THEN NULL ELSE {{
                id: bp.id,
                title: bp.title,
                teaser_md: bp.teaser_md,
                visibility: COALESCE(bp.visibility, 'private'),
                tags: tags,
                updated_at: toString(bp.updated_at)
            }} END
        ) AS bps
        RETURN e.id AS id,
               e.name AS name,
               e.company AS company,
               e.industry AS industry,
               e.description AS description,
               COALESCE(e.discoverable, true) AS discoverable,
               null AS active_follow_status,
               null AS any_follow_status,
               bps
        """
        rows = await neo4j_conn.execute_query(query, params)
        if not rows:
            return None
        data = rows[0]
        is_admin = viewer_role == "admin"
        bps_clean = []
        for bp in (data.get("bps") or []):
            if bp is None:
                continue
            tier = bp.get("visibility")
            can_open = False
            locked_reason: Optional[str] = None
            if is_admin or tier == "public":
                can_open = True
            elif tier == "followship":
                if data.get("active_follow_status") == "active":
                    can_open = True
                else:
                    locked_reason = "followship_no_follow"
            else:  # private
                locked_reason = "private"
            # Hide private BPs entirely from non-admin viewers (no info leak)
            if tier == "private" and not is_admin:
                continue
            bps_clean.append(
                {
                    **bp,
                    "tags": [t for t in (bp.get("tags") or []) if t.get("value")],
                    "can_open": can_open,
                    "locked_reason": locked_reason,
                }
            )
        # Build follow_status field — what the viewer needs to know:
        # - active follow → "active"
        # - any non-active follow (pending/denied) → that status
        # - no follow → null
        follow_status = data.get("active_follow_status") or data.get("any_follow_status")
        return {
            "id": data["id"],
            "name": data["name"],
            "company": data.get("company"),
            "industry": data.get("industry"),
            "description": data.get("description"),
            "discoverable": data.get("discoverable", True),
            "follow_status": follow_status,
            "bps": bps_clean,
        }

    async def update_entrepreneur(
        self,
        entrepreneur_id: str,
        **kwargs
    ) -> bool:
        """Update an entrepreneur's details."""
        if not neo4j_conn.is_connected():
            return False

        set_clauses = ["e.updated_at = datetime()"]
        params = {"id": entrepreneur_id, "platform": PLATFORM}

        for key, value in kwargs.items():
            if value is not None:
                set_clauses.append(f"e.{key} = ${key}")
                params[key] = value

        query = f"""
        MATCH (e:Entrepreneur {{id: $id, platform: $platform}})
        SET {', '.join(set_clauses)}
        RETURN e
        """
        result = await neo4j_conn.execute_query(query, params)
        return len(result) > 0

    # -------------------------------------------------------------------------
    # Business Plan Operations
    # -------------------------------------------------------------------------

    async def get_business_plan(self, bp_id: str) -> Optional[Dict[str, Any]]:
        """Get a business plan with its structure."""
        if not neo4j_conn.is_connected():
            return None

        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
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
    ) -> Optional[Dict[str, Any]]:
        """Create a new business plan for an entrepreneur."""
        if not neo4j_conn.is_connected():
            return None

        bp_id = str(uuid.uuid4())

        # Create BP and link to entrepreneur
        query = """
        MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        CREATE (bp:BusinessPlan {
            id: $bp_id,
            platform: $platform,
            title: $title,
            status: 'draft',
            created_at: datetime(),
            updated_at: datetime()
        })
        CREATE (e)-[:HAS_BP]->(bp)
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
               bp.created_at AS created_at
        """
        result = await neo4j_conn.execute_query(
            query,
            {
                "entrepreneur_id": entrepreneur_id,
                "platform": PLATFORM,
                "bp_id": bp_id,
                "title": title,
            }
        )

        if result:
            # Create default tabs
            await self._create_default_tabs(bp_id)
            return result[0]
        return None

    async def _create_default_tabs(self, bp_id: str) -> None:
        """Create default tabs for a business plan."""
        for tab in DEFAULT_TABS:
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
            await neo4j_conn.execute_query(
                query,
                {
                    "bp_id": bp_id,
                    "platform": PLATFORM,
                    "tab_id": tab_id,
                    **tab,
                }
            )

    async def get_bp_structure(self, bp_id: str) -> Optional[Dict[str, Any]]:
        """Get the full structure of a business plan (tabs and cards)."""
        if not neo4j_conn.is_connected():
            return None

        # Get BP with entrepreneur info
        bp_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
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
                   order_index: c.order_index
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

        return {
            **bp_data,
            "tabs": tabs,
        }

    async def update_bp_section(
        self,
        bp_id: str,
        section_slug: str,
        content: str,
        title: Optional[str] = None,
    ) -> bool:
        """Update or create a card in a specific section/tab."""
        if not neo4j_conn.is_connected():
            return False

        # Map section_name to tab slug
        slug_map = {
            "executive_summary": "executive-summary",
            "problem_solution": "problem-solution",
            "market_analysis": "market-analysis",
            "business_model": "business-model",
            "go_to_market": "go-to-market",
            "team": "team",
            "financials": "financials",
            "funding_request": "funding-request",
        }
        tab_slug = slug_map.get(section_slug, section_slug)

        # Find or create card in the tab
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})
        MERGE (t)-[:HAS_CARD]->(c:Card {title: $title, platform: $platform})
        ON CREATE SET c.id = $card_id,
                      c.content_md = $content,
                      c.order_index = 0,
                      c.created_at = datetime()
        ON MATCH SET c.content_md = $content,
                     c.updated_at = datetime()
        RETURN c.id AS card_id
        """
        result = await neo4j_conn.execute_query(
            query,
            {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "tab_slug": tab_slug,
                "title": title or tab_slug.replace("-", " ").title(),
                "content": content,
                "card_id": str(uuid.uuid4()),
            }
        )
        return len(result) > 0

    async def add_card_to_tab(
        self,
        bp_id: str,
        tab_slug: str,
        title: str,
        content: str,
    ) -> Optional[str]:
        """Add a new card to a specific tab."""
        if not neo4j_conn.is_connected():
            return None

        card_id = str(uuid.uuid4())

        # Get the current max order_index
        count_query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[:HAS_TAB]->(t:Tab {slug: $tab_slug, platform: $platform})-[:HAS_CARD]->(c:Card)
        RETURN COUNT(c) AS count
        """
        count_result = await neo4j_conn.execute_query(
            count_query,
            {"bp_id": bp_id, "tab_slug": tab_slug, "platform": PLATFORM}
        )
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
        RETURN c.id AS card_id
        """
        result = await neo4j_conn.execute_query(
            query,
            {
                "bp_id": bp_id,
                "platform": PLATFORM,
                "tab_slug": tab_slug,
                "card_id": card_id,
                "title": title,
                "content": content,
                "order_index": order_index,
            }
        )
        return result[0]["card_id"] if result else None

    async def update_card(
        self,
        card_id: str,
        content: Optional[str] = None,
        title: Optional[str] = None,
    ) -> bool:
        """Update a card's content."""
        if not neo4j_conn.is_connected():
            return False

        set_clauses = ["c.updated_at = datetime()"]
        params = {"card_id": card_id, "platform": PLATFORM}

        if content:
            set_clauses.append("c.content_md = $content")
            params["content"] = content
        if title:
            set_clauses.append("c.title = $title")
            params["title"] = title

        query = f"""
        MATCH (c:Card {{id: $card_id, platform: $platform}})
        SET {', '.join(set_clauses)}
        RETURN c
        """
        result = await neo4j_conn.execute_query(query, params)
        return len(result) > 0

    async def delete_card(self, card_id: str) -> bool:
        """Delete a card."""
        if not neo4j_conn.is_connected():
            return False

        query = """
        MATCH (c:Card {id: $card_id, platform: $platform})
        DETACH DELETE c
        """
        await neo4j_conn.execute_query(query, {"card_id": card_id, "platform": PLATFORM})
        return True

    async def delete_business_plan(self, bp_id: str) -> bool:
        """Delete a business plan and all its content."""
        if not neo4j_conn.is_connected():
            return False

        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        OPTIONAL MATCH (bp)-[:HAS_TAB]->(t:Tab {platform: $platform})
        OPTIONAL MATCH (t)-[:HAS_CARD]->(c:Card)
        DETACH DELETE bp, t, c
        """
        await neo4j_conn.execute_query(query, {"bp_id": bp_id, "platform": PLATFORM})
        return True


# Singleton instance
entrepreneur_service = EntrepreneurService()
