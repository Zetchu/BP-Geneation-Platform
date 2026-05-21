"""
WebSocket API routes for real-time updates.

Provides WebSocket endpoints for:
- Workflow status updates
- Data change notifications
- Agent action events
"""

from typing import Optional
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

from app.services.websocket_service import get_websocket_service

logger = logging.getLogger(__name__)

router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    entrepreneur_id: Optional[str] = Query(None),
    business_plan_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None)
):
    """
    WebSocket endpoint for real-time updates.

    Query parameters:
    - entrepreneur_id: Subscribe to updates for this entrepreneur
    - business_plan_id: Subscribe to updates for this business plan
    - session_id: Unique session identifier

    Client can send messages:
    - {"type": "ping"} -> Server responds with {"type": "pong"}
    - {"type": "subscribe", "entity_type": "business_plan", "entity_id": "..."}
    - {"type": "unsubscribe", "entity_type": "business_plan", "entity_id": "..."}

    Server sends messages:
    - {"event_type": "workflow_update", "entity_type": "business_plan", "entity_id": "...", "data": {...}}
    - {"event_type": "data_change", "entity_type": "card", "entity_id": "...", "data": {...}}
    - {"event_type": "agent_action", "entity_type": "agent", "entity_id": "...", "data": {...}}
    - {"event_type": "error", "entity_type": "business_plan", "entity_id": "...", "data": {...}}
    """
    ws_service = get_websocket_service()

    await ws_service.handle_connection(
        websocket,
        entrepreneur_id=entrepreneur_id,
        business_plan_id=business_plan_id
    )


@router.get("/ws/stats")
async def websocket_stats():
    """Get WebSocket connection statistics."""
    ws_service = get_websocket_service()
    return ws_service.get_stats()
