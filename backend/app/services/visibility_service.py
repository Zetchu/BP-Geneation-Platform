"""
Visibility Service — single source of truth for "what BPs can investor X see right now".

Every investor-side read of BP data MUST route through this service (or call
its `is_visible_to` predicate) before returning content. If a route reads
BP data without checking, that's a privacy bug.

Read-access rule (encoded in `visible_bps_for`):

    visible_bps_for(investor_id) =
         BPs where bp.visibility = 'public'
      UNION
         BPs whose owning entrepreneur has an ACTIVE :CAN_VIEW edge from
         this investor AND bp.visibility ∈ {'followship', 'public'}

`private` BPs are never visible to any investor regardless of follow.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"


class Visibility(str, Enum):
    PRIVATE = "private"
    FOLLOWSHIP = "followship"
    PUBLIC = "public"


VALID_VISIBILITY_VALUES = {v.value for v in Visibility}


class VisibilityService:
    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    # -------------------------------------------------------------- read

    async def visible_bps_for(
        self,
        investor_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """List BPs visible to this investor, newest-updated first.

        Encodes the access rule in a single Cypher query so the Python
        side cannot accidentally widen access by string-concatenating.
        """
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (bp:BusinessPlan {platform: $platform})
        MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        WHERE bp.visibility = 'public'
           OR (
                bp.visibility = 'followship'
                AND EXISTS {
                    MATCH (i:Investor {id: $investor_id, platform: $platform})
                          -[r:CAN_VIEW {status: 'active'}]->(e)
                }
           )
        RETURN bp.id AS id,
               bp.title AS title,
               bp.status AS status,
               bp.visibility AS visibility,
               toString(bp.updated_at) AS updated_at,
               e.id AS entrepreneur_id,
               e.name AS entrepreneur_name,
               e.company AS company,
               e.industry AS industry
        ORDER BY bp.updated_at DESC
        SKIP $offset LIMIT $limit
        """
        return await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "limit": limit,
                "offset": offset,
            },
        )

    async def is_visible_to(self, bp_id: str, investor_id: str) -> bool:
        """Cheap predicate: does this investor have read access to this BP?"""
        if not neo4j_conn.is_connected():
            return False
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        WHERE bp.visibility = 'public'
           OR (
                bp.visibility = 'followship'
                AND EXISTS {
                    MATCH (i:Investor {id: $investor_id, platform: $platform})
                          -[r:CAN_VIEW {status: 'active'}]->(e)
                }
           )
        RETURN bp.id AS id LIMIT 1
        """
        rows = await neo4j_conn.execute_query(
            query,
            {"platform": PLATFORM, "bp_id": bp_id, "investor_id": investor_id},
        )
        return bool(rows)

    # ------------------------------------------------------------ owners

    async def get_bp_owner(self, bp_id: str) -> Optional[str]:
        """Entrepreneur id that owns this BP, or None if the BP doesn't exist."""
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (e:Entrepreneur {platform: $platform})
              -[:HAS_BP]->(bp:BusinessPlan {id: $bp_id, platform: $platform})
        RETURN e.id AS entrepreneur_id LIMIT 1
        """
        rows = await neo4j_conn.execute_query(
            query, {"bp_id": bp_id, "platform": PLATFORM}
        )
        return rows[0]["entrepreneur_id"] if rows else None

    async def get_card_owner(self, card_id: str) -> Optional[str]:
        """Entrepreneur id that owns the BP containing this card, or None."""
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(:BusinessPlan)
              -[:HAS_TAB]->(:Tab)-[:HAS_CARD]->(c:Card {id: $card_id})
        RETURN e.id AS entrepreneur_id LIMIT 1
        """
        rows = await neo4j_conn.execute_query(
            query, {"card_id": card_id, "platform": PLATFORM}
        )
        return rows[0]["entrepreneur_id"] if rows else None

    async def get_conversation_owner(self, conversation_id: str) -> Optional[str]:
        """Entrepreneur id that owns this conversation, or None."""
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (c:Conversation {id: $conversation_id, platform: $platform})
        RETURN c.entrepreneur_id AS entrepreneur_id LIMIT 1
        """
        rows = await neo4j_conn.execute_query(
            query, {"conversation_id": conversation_id, "platform": PLATFORM}
        )
        return rows[0]["entrepreneur_id"] if rows else None

    # ------------------------------------------------------------- write

    async def set_bp_visibility(
        self,
        bp_id: str,
        tier: str,
    ) -> Optional[Dict[str, Any]]:
        """Update a BP's visibility tier. Validates against the enum."""
        if tier not in VALID_VISIBILITY_VALUES:
            raise ValueError(
                f"Invalid visibility tier '{tier}'. "
                f"Must be one of {sorted(VALID_VISIBILITY_VALUES)}."
            )
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        SET bp.visibility = $tier,
            bp.updated_at = datetime()
        RETURN bp.id AS id, bp.visibility AS visibility,
               toString(bp.updated_at) AS updated_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {"bp_id": bp_id, "platform": PLATFORM, "tier": tier},
        )
        return rows[0] if rows else None

    async def get_bp_visibility(self, bp_id: str) -> Optional[str]:
        """Returns the current visibility tier for a BP, or None if missing."""
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        RETURN COALESCE(bp.visibility, 'private') AS visibility
        """
        rows = await neo4j_conn.execute_query(
            query, {"bp_id": bp_id, "platform": PLATFORM}
        )
        return rows[0]["visibility"] if rows else None


# ------------------------------------------------------------- singleton

_visibility_service: Optional[VisibilityService] = None


def get_visibility_service() -> VisibilityService:
    global _visibility_service
    if _visibility_service is None:
        _visibility_service = VisibilityService()
    return _visibility_service
