"""
Follow Service — manages the (:Investor)-[:CAN_VIEW]->(:Entrepreneur) edge.

Two paths to access (per the user's spec in the brainstorm):

  A) Investor → Entrepreneur (request → entrepreneur approves)
     1. Investor calls `request_follow(investor_id, entrepreneur_id)` →
        edge created with status='pending', source='investor_request'.
     2. Entrepreneur calls `accept_follow` → edge becomes status='active'.
     3. Entrepreneur calls `deny_follow` → edge becomes status='denied'.

  B) Entrepreneur → Investor invite (auto-active)
     1. Entrepreneur calls `invite_investor(entrepreneur_id, investor_id)` →
        edge created with status='active' immediately, source='entrepreneur_invite'.
     2. Investor sees the entrepreneur's followship/public BPs at once.

Active edges are what `visibility_service.visible_bps_for` checks against
when a BP's tier is 'followship'. Pending and denied edges grant nothing.

Idempotency: re-creating an existing edge updates its status/timestamps
rather than producing duplicates (Cypher `MERGE`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"


VALID_STATUSES = {"pending", "active", "denied"}
VALID_SOURCES = {"investor_request", "entrepreneur_invite"}


class FollowService:
    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    # ───────────────────────────────────────────────── investor-initiated

    async def request_follow(
        self,
        investor_id: str,
        entrepreneur_id: str,
        message: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Investor requests access to an entrepreneur's followship-tier BPs.

        - If no edge exists → create with status='pending'.
        - If edge already 'active' → no-op (return current state).
        - If edge already 'pending' → refresh requested_at.
        - If edge was 'denied' → reset to 'pending' (entrepreneur can re-evaluate).
        """
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
        MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        MERGE (i)-[r:CAN_VIEW]->(e)
        ON CREATE SET
            r.status = 'pending',
            r.source = 'investor_request',
            r.message = $message,
            r.requested_at = datetime(),
            r.accepted_at = null
        ON MATCH SET
            r.status = CASE r.status
                WHEN 'active' THEN 'active'
                ELSE 'pending'
            END,
            r.message = COALESCE($message, r.message),
            r.requested_at = CASE r.status
                WHEN 'active' THEN r.requested_at
                ELSE datetime()
            END
        RETURN r.status AS status,
               r.source AS source,
               r.message AS message,
               toString(r.requested_at) AS requested_at,
               toString(r.accepted_at) AS accepted_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "entrepreneur_id": entrepreneur_id,
                "message": message,
            },
        )
        return rows[0] if rows else None

    # ───────────────────────────────────────────────── entrepreneur-initiated

    async def invite_investor(
        self,
        entrepreneur_id: str,
        investor_id: str,
        message: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Entrepreneur invites an investor → access is granted immediately.

        Idempotent: existing 'active' edge is left alone; 'pending'/'denied'
        edges flip to 'active' (entrepreneur invitation overrides their
        prior denial — the entrepreneur is the access authority).
        """
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
        MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        MERGE (i)-[r:CAN_VIEW]->(e)
        ON CREATE SET
            r.status = 'active',
            r.source = 'entrepreneur_invite',
            r.message = $message,
            r.requested_at = datetime(),
            r.accepted_at = datetime()
        ON MATCH SET
            r.status = 'active',
            r.source = COALESCE(r.source, 'entrepreneur_invite'),
            r.message = COALESCE($message, r.message),
            r.accepted_at = COALESCE(r.accepted_at, datetime())
        RETURN r.status AS status,
               r.source AS source,
               r.message AS message,
               toString(r.requested_at) AS requested_at,
               toString(r.accepted_at) AS accepted_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "entrepreneur_id": entrepreneur_id,
                "message": message,
            },
        )
        return rows[0] if rows else None

    # ───────────────────────────────────────────────── decisions on a request

    async def accept_follow(
        self,
        entrepreneur_id: str,
        investor_id: str,
    ) -> Optional[Dict[str, Any]]:
        return await self._set_status(entrepreneur_id, investor_id, "active")

    async def deny_follow(
        self,
        entrepreneur_id: str,
        investor_id: str,
    ) -> Optional[Dict[str, Any]]:
        return await self._set_status(entrepreneur_id, investor_id, "denied")

    async def revoke_follow(
        self,
        entrepreneur_id: str,
        investor_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Entrepreneur revokes a previously-active follow → status='denied'."""
        return await self._set_status(entrepreneur_id, investor_id, "denied")

    async def _set_status(
        self,
        entrepreneur_id: str,
        investor_id: str,
        new_status: str,
    ) -> Optional[Dict[str, Any]]:
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status '{new_status}'")
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
              -[r:CAN_VIEW]->(e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        SET r.status = $new_status,
            r.accepted_at = CASE WHEN $new_status = 'active' THEN datetime() ELSE r.accepted_at END
        RETURN r.status AS status,
               r.source AS source,
               r.message AS message,
               toString(r.requested_at) AS requested_at,
               toString(r.accepted_at) AS accepted_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "entrepreneur_id": entrepreneur_id,
                "new_status": new_status,
            },
        )
        return rows[0] if rows else None

    # ───────────────────────────────────────────────── reads

    async def list_pending_for_entrepreneur(
        self, entrepreneur_id: str
    ) -> List[Dict[str, Any]]:
        """Investors who have requested access and are awaiting a decision."""
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (i:Investor {platform: $platform})
              -[r:CAN_VIEW {status: 'pending'}]->
              (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        RETURN i.id AS investor_id,
               i.name AS investor_name,
               i.firm AS firm,
               i.email AS email,
               i.thesis_md AS thesis_md,
               r.message AS message,
               toString(r.requested_at) AS requested_at
        ORDER BY r.requested_at DESC
        """
        return await neo4j_conn.execute_query(
            query,
            {"platform": PLATFORM, "entrepreneur_id": entrepreneur_id},
        )

    async def list_active_for_entrepreneur(
        self, entrepreneur_id: str
    ) -> List[Dict[str, Any]]:
        """Investors with active access to this entrepreneur's followship BPs."""
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (i:Investor {platform: $platform})
              -[r:CAN_VIEW {status: 'active'}]->
              (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
        RETURN i.id AS investor_id,
               i.name AS investor_name,
               i.firm AS firm,
               i.email AS email,
               r.source AS source,
               toString(r.accepted_at) AS accepted_at
        ORDER BY r.accepted_at DESC
        """
        return await neo4j_conn.execute_query(
            query,
            {"platform": PLATFORM, "entrepreneur_id": entrepreneur_id},
        )

    async def list_follows_for_investor(
        self,
        investor_id: str,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Entrepreneurs the investor is connected to (any status, optionally filtered)."""
        if not neo4j_conn.is_connected():
            return []
        if status and status not in VALID_STATUSES:
            raise ValueError(f"Invalid status filter '{status}'")
        # Build optional status filter at query level (Cypher fragment)
        if status:
            query = """
            MATCH (i:Investor {id: $investor_id, platform: $platform})
                  -[r:CAN_VIEW {status: $status}]->
                  (e:Entrepreneur {platform: $platform})
            RETURN e.id AS entrepreneur_id,
                   e.name AS entrepreneur_name,
                   e.company AS company,
                   r.status AS status,
                   r.source AS source,
                   toString(r.requested_at) AS requested_at,
                   toString(r.accepted_at) AS accepted_at
            ORDER BY r.requested_at DESC
            """
            params = {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "status": status,
            }
        else:
            query = """
            MATCH (i:Investor {id: $investor_id, platform: $platform})
                  -[r:CAN_VIEW]->(e:Entrepreneur {platform: $platform})
            RETURN e.id AS entrepreneur_id,
                   e.name AS entrepreneur_name,
                   e.company AS company,
                   r.status AS status,
                   r.source AS source,
                   toString(r.requested_at) AS requested_at,
                   toString(r.accepted_at) AS accepted_at
            ORDER BY r.requested_at DESC
            """
            params = {"platform": PLATFORM, "investor_id": investor_id}
        return await neo4j_conn.execute_query(query, params)


# ────────────────────────────────────────────────────────── singleton

_follow_service: Optional[FollowService] = None


def get_follow_service() -> FollowService:
    global _follow_service
    if _follow_service is None:
        _follow_service = FollowService()
    return _follow_service
