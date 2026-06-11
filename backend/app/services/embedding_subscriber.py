"""
Debounced subscriber that re-embeds touched cards.

Wires into `neo4j_agent`'s DataChange events. When a card is updated/created,
the subscriber queues a re-embedding for that card after a short debounce
window (default 5s) so a burst of edits to the same card produces only one
embedding write.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, Optional, Set

from app.agents.neo4j_agent import DataChange, ChangeType, get_neo4j_agent
from app.services.embedding_service import embed_card

logger = logging.getLogger(__name__)


class EmbeddingSubscriber:
    """Debounces card-change events and triggers async re-embedding."""

    def __init__(self, debounce_seconds: float = 5.0):
        self.debounce_seconds = debounce_seconds
        self._pending: Dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    def handler(self, change: DataChange) -> None:
        """Synchronous entry point matching `register_event_handler`'s
        signature. Schedules async work without blocking the publisher."""
        if change.entity_type != "card":
            return
        if change.change_type not in (ChangeType.CREATE, ChangeType.UPDATE):
            return
        card_id = change.entity_id
        if not card_id:
            return
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            return
        loop.create_task(self._schedule(card_id))

    async def _schedule(self, card_id: str) -> None:
        async with self._lock:
            existing = self._pending.get(card_id)
            if existing and not existing.done():
                existing.cancel()
            self._pending[card_id] = asyncio.create_task(self._run(card_id))

    async def _run(self, card_id: str) -> None:
        try:
            await asyncio.sleep(self.debounce_seconds)
            await embed_card(card_id)
            logger.info(f"Re-embedded card {card_id}")
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.error(f"Failed to re-embed card {card_id}: {e}")
        finally:
            async with self._lock:
                self._pending.pop(card_id, None)


_subscriber: Optional[EmbeddingSubscriber] = None


def install_embedding_subscriber() -> EmbeddingSubscriber:
    """Idempotent install. Call once at app startup."""
    global _subscriber
    if _subscriber is not None:
        return _subscriber
    _subscriber = EmbeddingSubscriber()
    get_neo4j_agent().register_event_handler(_subscriber.handler)
    logger.info("Embedding subscriber installed (debounce=5s)")
    return _subscriber
