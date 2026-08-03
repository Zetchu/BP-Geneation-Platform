"""
Agent-change review — the "accept or undo" layer over agent card writes.

The entrepreneur agent writes cards through `Neo4jStorageBackend` (write_file /
edit_file), which commits to Neo4j synchronously. That's deliberate: the agent
frequently reads a card back mid-turn, so deferring the write until a human
approves would make it read stale content and break multi-step drafting.

Instead we keep the write immediate but make it *reversible and visible*:

  * before an edit lands, the current content is snapshotted as a CardVersion
  * the card is flagged `review_state = 'unreviewed'` with a pointer to that
    baseline snapshot
  * the UI diffs baseline -> current and offers Accept (clear the flag) or
    Undo (restore the baseline, or delete the card when the agent created it)

Card properties owned by this module:
  review_state          'unreviewed' while awaiting a decision, else removed
  review_kind           'create' | 'update' — undo deletes vs restores
  review_baseline_id    CardVersion.id holding pre-change content (null on create)
  review_changed_at     when the agent touched it
  review_agent          which agent made the change

The baseline is always the newest snapshot for its card, so the 20-version
retention prune in `neo4j_agent.update_card` can never evict it.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

REVIEW_UNREVIEWED = "unreviewed"


class CardReviewService:
    """Snapshot / flag / accept / undo for agent-authored card changes."""

    # ── write path (called from the storage backend) ────────────────────

    async def snapshot_and_flag_update(
        self, card_id: str, agent_name: str = "bp_agent"
    ) -> Optional[str]:
        """Snapshot a card's current content, then flag it as unreviewed.

        Returns the baseline CardVersion id, or None if the snapshot failed —
        callers must not block the agent's write on review bookkeeping.
        """
        if not neo4j_conn.is_connected():
            return None
        version_id = str(uuid.uuid4())
        try:
            await neo4j_conn.execute_query(
                """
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
                SET c.review_state = $state,
                    c.review_kind = 'update',
                    c.review_baseline_id = $version_id,
                    c.review_changed_at = datetime(),
                    c.review_agent = $agent_name
                """,
                {
                    "card_id": card_id,
                    "platform": PLATFORM,
                    "version_id": version_id,
                    "agent_name": agent_name,
                    "state": REVIEW_UNREVIEWED,
                },
            )
            return version_id
        except Exception as err:  # noqa: BLE001 — never break the agent write
            logger.warning("Review snapshot failed for card %s: %s", card_id, err)
            return None

    async def flag_created(
        self, card_id: str, agent_name: str = "bp_agent"
    ) -> None:
        """Flag a freshly agent-created card. No baseline — undo deletes it."""
        if not neo4j_conn.is_connected():
            return
        try:
            await neo4j_conn.execute_query(
                """
                MATCH (c:Card {id: $card_id, platform: $platform})
                SET c.review_state = $state,
                    c.review_kind = 'create',
                    c.review_baseline_id = null,
                    c.review_changed_at = datetime(),
                    c.review_agent = $agent_name
                """,
                {
                    "card_id": card_id,
                    "platform": PLATFORM,
                    "agent_name": agent_name,
                    "state": REVIEW_UNREVIEWED,
                },
            )
        except Exception as err:  # noqa: BLE001
            logger.warning("Review flag failed for card %s: %s", card_id, err)

    # ── read path ───────────────────────────────────────────────────────

    async def list_pending(self, bp_id: str) -> List[Dict[str, Any]]:
        """Every unreviewed card in a BP, with its baseline content.

        The frontend diffs `baseline_content` against `content_md`; for a
        created card `baseline_content` is null, which renders as all-added.
        """
        if not neo4j_conn.is_connected():
            return []
        rows = await neo4j_conn.execute_query(
            """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
                  -[:HAS_TAB]->(t:Tab)-[:HAS_CARD]->(c:Card)
            WHERE c.review_state = $state
            OPTIONAL MATCH (c)-[:HAS_VERSION]->(v:CardVersion)
            WHERE v.id = c.review_baseline_id
            RETURN c.id AS card_id,
                   c.title AS title,
                   c.content_md AS content_md,
                   c.review_kind AS kind,
                   c.review_agent AS agent_name,
                   toString(c.review_changed_at) AS changed_at,
                   t.slug AS tab_slug,
                   t.name AS tab_name,
                   v.content_md AS baseline_content,
                   v.title AS baseline_title
            ORDER BY c.review_changed_at DESC
            """,
            {"bp_id": bp_id, "platform": PLATFORM, "state": REVIEW_UNREVIEWED},
        )
        return rows or []

    # ── decisions ───────────────────────────────────────────────────────

    async def accept(self, card_id: str) -> bool:
        """Keep the change: clear the review flags, leave content as-is."""
        if not neo4j_conn.is_connected():
            return False
        rows = await neo4j_conn.execute_query(
            """
            MATCH (c:Card {id: $card_id, platform: $platform})
            REMOVE c.review_state, c.review_kind,
                   c.review_baseline_id, c.review_changed_at, c.review_agent
            RETURN c.id AS id
            """,
            {"card_id": card_id, "platform": PLATFORM},
        )
        return bool(rows)

    async def undo(self, card_id: str) -> Dict[str, Any]:
        """Revert the change.

        'update' restores the baseline snapshot's title + content; 'create'
        deletes the card outright, since there is nothing to revert to.
        Returns {"action": "restored"|"deleted"|"noop", "bp_id": ...}.
        """
        if not neo4j_conn.is_connected():
            return {"action": "noop"}

        info = await neo4j_conn.execute_query(
            """
            MATCH (bp:BusinessPlan {platform: $platform})-[:HAS_TAB]->(t:Tab)
                  -[:HAS_CARD]->(c:Card {id: $card_id, platform: $platform})
            RETURN c.review_kind AS kind,
                   c.review_baseline_id AS baseline_id,
                   bp.id AS bp_id
            """,
            {"card_id": card_id, "platform": PLATFORM},
        )
        if not info:
            return {"action": "noop"}
        kind = info[0].get("kind")
        baseline_id = info[0].get("baseline_id")
        bp_id = info[0].get("bp_id")

        if kind == "create":
            await neo4j_conn.execute_query(
                "MATCH (c:Card {id: $card_id, platform: $platform}) DETACH DELETE c",
                {"card_id": card_id, "platform": PLATFORM},
            )
            return {"action": "deleted", "bp_id": bp_id}

        if not baseline_id:
            # Flagged as an update but the snapshot is gone — clearing the flag
            # is the only honest option; silently keeping it pending would
            # leave an Undo button that can never work.
            await self.accept(card_id)
            return {"action": "noop", "bp_id": bp_id}

        await neo4j_conn.execute_query(
            """
            MATCH (c:Card {id: $card_id, platform: $platform})
                  -[:HAS_VERSION]->(v:CardVersion {id: $baseline_id})
            SET c.content_md = v.content_md,
                c.title = v.title,
                c.updated_at = datetime()
            REMOVE c.review_state, c.review_kind,
                   c.review_baseline_id, c.review_changed_at, c.review_agent
            """,
            {"card_id": card_id, "platform": PLATFORM, "baseline_id": baseline_id},
        )
        return {"action": "restored", "bp_id": bp_id}

    async def accept_all(self, bp_id: str) -> int:
        if not neo4j_conn.is_connected():
            return 0
        rows = await neo4j_conn.execute_query(
            """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
                  -[:HAS_TAB]->(:Tab)-[:HAS_CARD]->(c:Card)
            WHERE c.review_state = $state
            REMOVE c.review_state, c.review_kind,
                   c.review_baseline_id, c.review_changed_at, c.review_agent
            RETURN count(c) AS n
            """,
            {"bp_id": bp_id, "platform": PLATFORM, "state": REVIEW_UNREVIEWED},
        )
        return int(rows[0]["n"]) if rows else 0

    async def undo_all(self, bp_id: str) -> int:
        """Undo every pending change. Sequential — creates delete nodes and
        updates restore, so a single Cypher statement can't express both."""
        pending = await self.list_pending(bp_id)
        for row in pending:
            await self.undo(row["card_id"])
        return len(pending)


_service: Optional[CardReviewService] = None


def get_card_review_service() -> CardReviewService:
    global _service
    if _service is None:
        _service = CardReviewService()
    return _service
