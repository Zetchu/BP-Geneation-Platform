"""
Search budget service — daily per-actor caps for external search calls.

Protects against runaway API spend on Tavily and Google Places. Each actor
(entrepreneur or investor) has separate counters for web vs maps. The key
resets naturally on UTC date rollover — there's no cron; we just key by
the current date and a stale row from yesterday is ignored.

Schema:
    (:DailySearchBudget {
        actor_key,      # e.g. "ent:<bp_id>" or "inv:<investor_id>"
        date_utc,       # 'YYYY-MM-DD'
        web_count,
        maps_count,
        last_used_at,
    })
    UNIQUE on (actor_key, date_utc)

The actor_key uses bp_id on the entrepreneur side because research is
naturally scoped to a single BP's drafting session, not the entrepreneur
across all their plans. On the investor side, investor_id is the natural
scope (one investor, many BPs they may search across).
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Literal, Optional, Tuple

from app.core.config import settings
from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

SearchKind = Literal["web", "maps"]


def _utc_today() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def _budget_for(kind: SearchKind) -> int:
    if kind == "web":
        return settings.daily_web_search_budget
    return settings.daily_maps_search_budget


class SearchBudgetService:
    """Check + increment per-actor daily call counters."""

    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    async def check_and_increment(
        self,
        actor_key: str,
        kind: SearchKind,
    ) -> Tuple[bool, int, int]:
        """Atomically increment if under budget.

        Returns (allowed, used_after, limit). When `allowed=False`, the call
        was blocked — the agent tool should bubble up an error to the LLM.
        Treats "Neo4j unavailable" as fail-open (allow the call) so a DB
        outage doesn't paralyse the agent.
        """
        if not neo4j_conn.is_connected():
            logger.warning("budget service: neo4j unavailable, fail-open")
            return True, 0, _budget_for(kind)

        date_utc = _utc_today()
        limit = _budget_for(kind)
        col = "web_count" if kind == "web" else "maps_count"

        # Single atomic increment in Cypher: read, check, increment.
        query = f"""
        MERGE (b:DailySearchBudget {{actor_key: $actor_key, date_utc: $date_utc}})
          ON CREATE SET b.web_count = 0, b.maps_count = 0,
                        b.created_at = datetime()
        WITH b, b.{col} AS used
        FOREACH (_ IN CASE WHEN used < $limit THEN [1] ELSE [] END |
            SET b.{col} = b.{col} + 1,
                b.last_used_at = datetime()
        )
        RETURN b.{col} AS used_after, used < $limit AS allowed
        """
        rows = await neo4j_conn.execute_query(
            query,
            {"actor_key": actor_key, "date_utc": date_utc, "limit": limit},
        )
        if not rows:
            return True, 0, limit
        allowed = bool(rows[0].get("allowed"))
        used_after = int(rows[0].get("used_after") or 0)
        return allowed, used_after, limit


_singleton: Optional[SearchBudgetService] = None


def get_search_budget_service() -> SearchBudgetService:
    global _singleton
    if _singleton is None:
        _singleton = SearchBudgetService()
    return _singleton
