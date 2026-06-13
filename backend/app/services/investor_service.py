"""
Investor Service — Neo4j operations for investor profiles + their workspace.

Mirrors the shape of `entrepreneur_service.py` so the app's mental model is:
two sibling persona node types — `:Entrepreneur` and `:Investor` — both
scoped by the same `platform` flag, both addressed by `id`, both backed by
a Deep Agent and a workspace (Data Room for entrepreneurs, an analogous
"InvestorWorkspace" for investors — the Data Room service is generalised
in P3).

Auth model for v1 is THIN — `X-Investor-Id` header is trusted blindly.
DO NOT expose this surface to the open internet without an edge auth
layer (Cloudflare Access, etc.). See plan §"Known risks worth flagging".
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"


class InvestorService:
    """CRUD + lookups for the `:Investor` node type."""

    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    # ----------------------------------------------------------------- read

    async def list_investors(self) -> List[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (i:Investor {platform: $platform})
        OPTIONAL MATCH (i)-[r:CAN_VIEW]->(:Entrepreneur)
        WITH i, COUNT(r) AS following_count
        RETURN i.id AS id,
               i.name AS name,
               i.email AS email,
               i.firm AS firm,
               i.thesis_md AS thesis_md,
               toString(i.created_at) AS created_at,
               following_count
        ORDER BY i.created_at DESC
        """
        return await neo4j_conn.execute_query(query, {"platform": PLATFORM})

    async def get_investor(self, investor_id: str) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (i:Investor {id: $id, platform: $platform})
        OPTIONAL MATCH (i)-[r:CAN_VIEW]->(e:Entrepreneur {platform: $platform})
        RETURN i.id AS id,
               i.name AS name,
               i.email AS email,
               i.firm AS firm,
               i.thesis_md AS thesis_md,
               toString(i.created_at) AS created_at,
               toString(i.updated_at) AS updated_at,
               COLLECT(DISTINCT {
                   entrepreneur_id: e.id,
                   entrepreneur_name: e.name,
                   company: e.company,
                   status: r.status,
                   source: r.source,
                   requested_at: toString(r.requested_at),
                   accepted_at: toString(r.accepted_at)
               }) AS follows
        """
        rows = await neo4j_conn.execute_query(
            query, {"id": investor_id, "platform": PLATFORM}
        )
        if not rows:
            return None
        data = rows[0]
        data["follows"] = [f for f in data["follows"] if f.get("entrepreneur_id")]
        return data

    # ----------------------------------------------------------------- write

    async def create_investor(
        self,
        name: str,
        email: Optional[str] = None,
        firm: Optional[str] = None,
        thesis_md: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return None
        investor_id = str(uuid.uuid4())
        query = """
        CREATE (i:Investor {
            id: $id,
            platform: $platform,
            name: $name,
            email: $email,
            firm: $firm,
            thesis_md: $thesis_md,
            created_at: datetime(),
            updated_at: datetime()
        })
        RETURN i.id AS id,
               i.name AS name,
               i.email AS email,
               i.firm AS firm,
               i.thesis_md AS thesis_md,
               toString(i.created_at) AS created_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "id": investor_id,
                "platform": PLATFORM,
                "name": name,
                "email": email,
                "firm": firm,
                "thesis_md": thesis_md,
            },
        )
        return rows[0] if rows else None

    async def update_investor(
        self,
        investor_id: str,
        **kwargs: Any,
    ) -> Optional[Dict[str, Any]]:
        """Patch any of name / email / firm / thesis_md."""
        if not neo4j_conn.is_connected():
            return None
        allowed = {"name", "email", "firm", "thesis_md"}
        sets = ["i.updated_at = datetime()"]
        params: Dict[str, Any] = {"id": investor_id, "platform": PLATFORM}
        for key, value in kwargs.items():
            if key in allowed and value is not None:
                sets.append(f"i.{key} = ${key}")
                params[key] = value
        if len(sets) == 1:
            return await self.get_investor(investor_id)
        query = f"""
        MATCH (i:Investor {{id: $id, platform: $platform}})
        SET {', '.join(sets)}
        RETURN i.id AS id, i.name AS name, i.email AS email, i.firm AS firm,
               i.thesis_md AS thesis_md
        """
        rows = await neo4j_conn.execute_query(query, params)
        return rows[0] if rows else None

    async def delete_investor(self, investor_id: str) -> bool:
        """Hard delete. Cascades to the investor's CAN_VIEW edges and any
        :Conversation owned by them. The InvestorWorkspace + its files
        will be cleaned up by P3 when the workspace cascade is wired."""
        if not neo4j_conn.is_connected():
            return False
        query = """
        MATCH (i:Investor {id: $id, platform: $platform})
        OPTIONAL MATCH (i)-[r:CAN_VIEW]->(:Entrepreneur)
        OPTIONAL MATCH (i)-[hc:HAS_CONVERSATION]->(c:Conversation)
        OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
        DETACH DELETE i, c, m
        RETURN true AS ok
        """
        rows = await neo4j_conn.execute_query(
            query, {"id": investor_id, "platform": PLATFORM}
        )
        return bool(rows)


# ------------------------------------------------------------- singleton

_investor_service: Optional[InvestorService] = None


def get_investor_service() -> InvestorService:
    global _investor_service
    if _investor_service is None:
        _investor_service = InvestorService()
    return _investor_service


# ─── Saved searches (P9) ────────────────────────────────────────────────


class SavedSearchService:
    """Per-investor saved RAG queries.

    Schema: `(:Investor)-[:HAS_SAVED_SEARCH]->(:SavedSearch {id, name,
    query, created_at})`. No vector or tag pre-resolution stored — the
    query is re-run live so it tracks new BPs.
    """

    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    async def list(self, investor_id: str) -> List[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
              -[:HAS_SAVED_SEARCH]->(s:SavedSearch)
        RETURN s.id AS id, s.name AS name, s.query AS query,
               toString(s.created_at) AS created_at
        ORDER BY s.created_at DESC
        """
        return await neo4j_conn.execute_query(
            query, {"investor_id": investor_id, "platform": PLATFORM}
        )

    async def create(
        self, investor_id: str, name: str, query: str
    ) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return None
        sid = str(uuid.uuid4())
        cypher = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
        CREATE (s:SavedSearch {
            id: $sid, name: $name, query: $query, created_at: datetime()
        })
        CREATE (i)-[:HAS_SAVED_SEARCH]->(s)
        RETURN s.id AS id, s.name AS name, s.query AS query,
               toString(s.created_at) AS created_at
        """
        rows = await neo4j_conn.execute_query(
            cypher,
            {
                "investor_id": investor_id,
                "platform": PLATFORM,
                "sid": sid,
                "name": name,
                "query": query,
            },
        )
        return rows[0] if rows else None

    async def delete(self, investor_id: str, search_id: str) -> bool:
        if not neo4j_conn.is_connected():
            return False
        cypher = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
              -[:HAS_SAVED_SEARCH]->(s:SavedSearch {id: $sid})
        DETACH DELETE s
        RETURN COUNT(*) AS removed
        """
        rows = await neo4j_conn.execute_query(
            cypher,
            {
                "investor_id": investor_id,
                "platform": PLATFORM,
                "sid": search_id,
            },
        )
        return bool(rows and rows[0].get("removed", 0))


_saved_search_service: Optional[SavedSearchService] = None


def get_saved_search_service() -> SavedSearchService:
    global _saved_search_service
    if _saved_search_service is None:
        _saved_search_service = SavedSearchService()
    return _saved_search_service
