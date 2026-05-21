"""
WebSocket Service - Real-time UI updates.

Provides WebSocket connections for:
- Workflow status updates
- Agent action notifications
- Data change events from Neo4jAgent
"""

from typing import Dict, List, Optional, Any, Set
from dataclasses import dataclass, field
from datetime import datetime
import logging
import asyncio
import json

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


@dataclass
class WebSocketMessage:
    """WebSocket message format."""
    event_type: str  # workflow_update, data_change, agent_action, error
    entity_type: str  # business_plan, entrepreneur, card, etc.
    entity_id: str
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_json(self) -> str:
        return json.dumps({
            "event_type": self.event_type,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "data": self.data,
            "timestamp": self.timestamp
        })


class ConnectionManager:
    """Manages WebSocket connections."""

    def __init__(self):
        # Map: entrepreneur_id -> Set[WebSocket]
        self._entrepreneur_connections: Dict[str, Set[WebSocket]] = {}
        # Map: business_plan_id -> Set[WebSocket]
        self._bp_connections: Dict[str, Set[WebSocket]] = {}
        # Map: session_id -> WebSocket
        self._session_connections: Dict[str, WebSocket] = {}
        # All active connections
        self._active_connections: Set[WebSocket] = set()

    async def connect(
        self,
        websocket: WebSocket,
        entrepreneur_id: Optional[str] = None,
        business_plan_id: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> None:
        """Accept a WebSocket connection and register subscriptions."""
        await websocket.accept()

        self._active_connections.add(websocket)

        if entrepreneur_id:
            if entrepreneur_id not in self._entrepreneur_connections:
                self._entrepreneur_connections[entrepreneur_id] = set()
            self._entrepreneur_connections[entrepreneur_id].add(websocket)

        if business_plan_id:
            if business_plan_id not in self._bp_connections:
                self._bp_connections[business_plan_id] = set()
            self._bp_connections[business_plan_id].add(websocket)

        if session_id:
            self._session_connections[session_id] = websocket

        logger.info(f"WebSocket connected: entrepreneur={entrepreneur_id}, bp={business_plan_id}")

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket connection."""
        self._active_connections.discard(websocket)

        # Remove from entrepreneur subscriptions
        for connections in self._entrepreneur_connections.values():
            connections.discard(websocket)

        # Remove from BP subscriptions
        for connections in self._bp_connections.values():
            connections.discard(websocket)

        # Remove from session connections
        session_ids_to_remove = [
            sid for sid, ws in self._session_connections.items()
            if ws == websocket
        ]
        for sid in session_ids_to_remove:
            del self._session_connections[sid]

        logger.info("WebSocket disconnected")

    async def send_to_entrepreneur(
        self,
        entrepreneur_id: str,
        message: WebSocketMessage
    ) -> int:
        """Send a message to all connections for an entrepreneur."""
        connections = self._entrepreneur_connections.get(entrepreneur_id, set())
        sent_count = 0

        for websocket in list(connections):
            try:
                await websocket.send_text(message.to_json())
                sent_count += 1
            except Exception as e:
                logger.warning(f"Failed to send to WebSocket: {e}")
                self.disconnect(websocket)

        return sent_count

    async def send_to_business_plan(
        self,
        business_plan_id: str,
        message: WebSocketMessage
    ) -> int:
        """Send a message to all connections for a business plan."""
        connections = self._bp_connections.get(business_plan_id, set())
        sent_count = 0

        for websocket in list(connections):
            try:
                await websocket.send_text(message.to_json())
                sent_count += 1
            except Exception as e:
                logger.warning(f"Failed to send to WebSocket: {e}")
                self.disconnect(websocket)

        return sent_count

    async def send_to_session(
        self,
        session_id: str,
        message: WebSocketMessage
    ) -> bool:
        """Send a message to a specific session."""
        websocket = self._session_connections.get(session_id)
        if not websocket:
            return False

        try:
            await websocket.send_text(message.to_json())
            return True
        except Exception as e:
            logger.warning(f"Failed to send to session WebSocket: {e}")
            self.disconnect(websocket)
            return False

    async def broadcast(self, message: WebSocketMessage) -> int:
        """Broadcast a message to all connections."""
        sent_count = 0

        for websocket in list(self._active_connections):
            try:
                await websocket.send_text(message.to_json())
                sent_count += 1
            except Exception as e:
                logger.warning(f"Failed to broadcast to WebSocket: {e}")
                self.disconnect(websocket)

        return sent_count

    def get_connection_count(self) -> Dict[str, int]:
        """Get connection statistics."""
        return {
            "total": len(self._active_connections),
            "entrepreneur_subscriptions": len(self._entrepreneur_connections),
            "bp_subscriptions": len(self._bp_connections),
            "sessions": len(self._session_connections)
        }


class WebSocketService:
    """Service for managing WebSocket communications."""

    def __init__(self):
        self.manager = ConnectionManager()

    async def connect(
        self,
        websocket: WebSocket,
        entrepreneur_id: Optional[str] = None,
        business_plan_id: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> None:
        """Connect a WebSocket client."""
        await self.manager.connect(websocket, entrepreneur_id, business_plan_id, session_id)

    def disconnect(self, websocket: WebSocket) -> None:
        """Disconnect a WebSocket client."""
        self.manager.disconnect(websocket)

    async def handle_connection(
        self,
        websocket: WebSocket,
        entrepreneur_id: Optional[str] = None,
        business_plan_id: Optional[str] = None
    ) -> None:
        """Handle a WebSocket connection lifecycle."""
        await self.connect(websocket, entrepreneur_id, business_plan_id)

        try:
            while True:
                # Keep connection alive, handle client messages
                data = await websocket.receive_text()
                try:
                    message = json.loads(data)
                    await self._handle_client_message(websocket, message)
                except json.JSONDecodeError:
                    logger.warning(f"Invalid JSON received: {data}")
        except WebSocketDisconnect:
            self.disconnect(websocket)
        except Exception as e:
            logger.error(f"WebSocket error: {e}")
            self.disconnect(websocket)

    async def _handle_client_message(
        self,
        websocket: WebSocket,
        message: Dict[str, Any]
    ) -> None:
        """Handle messages from clients."""
        msg_type = message.get("type")

        if msg_type == "ping":
            # Respond to ping with pong
            await websocket.send_text(json.dumps({"type": "pong"}))

        elif msg_type == "subscribe":
            # Subscribe to additional entities
            entity_type = message.get("entity_type")
            entity_id = message.get("entity_id")

            if entity_type == "entrepreneur":
                if entity_id not in self.manager._entrepreneur_connections:
                    self.manager._entrepreneur_connections[entity_id] = set()
                self.manager._entrepreneur_connections[entity_id].add(websocket)

            elif entity_type == "business_plan":
                if entity_id not in self.manager._bp_connections:
                    self.manager._bp_connections[entity_id] = set()
                self.manager._bp_connections[entity_id].add(websocket)

        elif msg_type == "unsubscribe":
            # Unsubscribe from entities
            entity_type = message.get("entity_type")
            entity_id = message.get("entity_id")

            if entity_type == "entrepreneur":
                connections = self.manager._entrepreneur_connections.get(entity_id, set())
                connections.discard(websocket)

            elif entity_type == "business_plan":
                connections = self.manager._bp_connections.get(entity_id, set())
                connections.discard(websocket)

    # Event publishing methods
    async def publish_workflow_update(
        self,
        business_plan_id: str,
        status: str,
        current_step: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """Publish a workflow status update."""
        message = WebSocketMessage(
            event_type="workflow_update",
            entity_type="business_plan",
            entity_id=business_plan_id,
            data={
                "status": status,
                "current_step": current_step,
                **(data or {})
            }
        )
        await self.manager.send_to_business_plan(business_plan_id, message)

    async def publish_data_change(
        self,
        entity_type: str,
        entity_id: str,
        change_type: str,
        data: Optional[Dict[str, Any]] = None,
        business_plan_id: Optional[str] = None,
        entrepreneur_id: Optional[str] = None
    ) -> None:
        """Publish a data change event."""
        message = WebSocketMessage(
            event_type="data_change",
            entity_type=entity_type,
            entity_id=entity_id,
            data={
                "change_type": change_type,
                **(data or {})
            }
        )

        # Send to relevant connections
        if business_plan_id:
            await self.manager.send_to_business_plan(business_plan_id, message)
        if entrepreneur_id:
            await self.manager.send_to_entrepreneur(entrepreneur_id, message)

    async def publish_agent_action(
        self,
        business_plan_id: str,
        agent_name: str,
        action: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """Publish an agent action event."""
        message = WebSocketMessage(
            event_type="agent_action",
            entity_type="agent",
            entity_id=agent_name,
            data={
                "business_plan_id": business_plan_id,
                "action": action,
                **(data or {})
            }
        )
        await self.manager.send_to_business_plan(business_plan_id, message)

    async def publish_error(
        self,
        business_plan_id: str,
        error_message: str,
        error_details: Optional[Dict[str, Any]] = None
    ) -> None:
        """Publish an error event."""
        message = WebSocketMessage(
            event_type="error",
            entity_type="business_plan",
            entity_id=business_plan_id,
            data={
                "message": error_message,
                **(error_details or {})
            }
        )
        await self.manager.send_to_business_plan(business_plan_id, message)

    async def publish_export_status(
        self,
        business_plan_id: str,
        job_id: str,
        status: str,
        step: str = "",
        progress: int = 0,
        folder_path: Optional[str] = None,
        files: Optional[List[Dict[str, Any]]] = None,
        error: Optional[str] = None,
    ) -> None:
        """Publish an investor-pack export progress event.

        `status` is one of: started, excel_running, excel_done, word_running,
        word_done, pdf_running, pdf_done, complete, failed.
        """
        data: Dict[str, Any] = {
            "job_id": job_id,
            "status": status,
            "step": step,
            "progress": progress,
        }
        if folder_path is not None:
            data["folder_path"] = folder_path
        if files is not None:
            data["files"] = files
        if error is not None:
            data["error"] = error
        message = WebSocketMessage(
            event_type="export_status",
            entity_type="business_plan",
            entity_id=business_plan_id,
            data=data,
        )
        await self.manager.send_to_business_plan(business_plan_id, message)

    def get_stats(self) -> Dict[str, int]:
        """Get WebSocket connection statistics."""
        return self.manager.get_connection_count()


# Singleton instance
_websocket_service: Optional[WebSocketService] = None


def get_websocket_service() -> WebSocketService:
    """Get the WebSocketService singleton."""
    global _websocket_service
    if _websocket_service is None:
        _websocket_service = WebSocketService()
    return _websocket_service


# Export for convenience
websocket_service = get_websocket_service()
