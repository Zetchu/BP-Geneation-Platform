"""
Agent Debugger Service - Robust testing and debugging for BP agents.

This service provides:
- Structured logging with correlation IDs
- Tool execution testing
- Conversation replay
- Request/response inspection
- Performance metrics
"""

from typing import Optional, Dict, Any, List, Callable, AsyncGenerator
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
import json
import logging
import uuid
import time
import asyncio

logger = logging.getLogger(__name__)


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass
class AgentEvent:
    """Structured event for agent debugging."""
    timestamp: str
    event_type: str
    correlation_id: str
    agent_name: str
    data: Dict[str, Any]
    duration_ms: Optional[float] = None
    level: LogLevel = LogLevel.INFO

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ToolExecution:
    """Record of a tool execution."""
    tool_name: str
    arguments: Dict[str, Any]
    result: Dict[str, Any]
    success: bool
    duration_ms: float
    error: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class ConversationTurn:
    """Single turn in a conversation."""
    turn_id: str
    user_message: str
    assistant_response: str
    tool_executions: List[ToolExecution]
    duration_ms: float
    tokens_used: Optional[int] = None
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class DebugSession:
    """Debug session containing all events and metrics."""
    session_id: str
    entrepreneur_id: Optional[str]
    business_plan_id: Optional[str]
    agent_name: str
    started_at: str
    events: List[AgentEvent] = field(default_factory=list)
    turns: List[ConversationTurn] = field(default_factory=list)
    tool_executions: List[ToolExecution] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)


class AgentDebugger:
    """
    Debugger for BP agents with structured logging and testing capabilities.
    """

    def __init__(self, max_sessions: int = 100):
        self.sessions: Dict[str, DebugSession] = {}
        self.max_sessions = max_sessions
        self.active_session_id: Optional[str] = None
        self._event_handlers: List[Callable[[AgentEvent], None]] = []

    def create_session(
        self,
        agent_name: str,
        entrepreneur_id: Optional[str] = None,
        business_plan_id: Optional[str] = None,
    ) -> str:
        """Create a new debug session."""
        session_id = str(uuid.uuid4())

        # Cleanup old sessions if needed
        if len(self.sessions) >= self.max_sessions:
            oldest_key = min(self.sessions.keys(), key=lambda k: self.sessions[k].started_at)
            del self.sessions[oldest_key]

        self.sessions[session_id] = DebugSession(
            session_id=session_id,
            entrepreneur_id=entrepreneur_id,
            business_plan_id=business_plan_id,
            agent_name=agent_name,
            started_at=datetime.utcnow().isoformat(),
        )

        self.active_session_id = session_id
        self.log_event("session_started", agent_name, {"session_id": session_id})
        return session_id

    def get_session(self, session_id: str) -> Optional[DebugSession]:
        """Get a debug session by ID."""
        return self.sessions.get(session_id)

    def get_active_session(self) -> Optional[DebugSession]:
        """Get the currently active session."""
        if self.active_session_id:
            return self.sessions.get(self.active_session_id)
        return None

    def log_event(
        self,
        event_type: str,
        agent_name: str,
        data: Dict[str, Any],
        level: LogLevel = LogLevel.INFO,
        duration_ms: Optional[float] = None,
        session_id: Optional[str] = None,
    ) -> AgentEvent:
        """Log a structured event."""
        correlation_id = str(uuid.uuid4())[:8]

        event = AgentEvent(
            timestamp=datetime.utcnow().isoformat(),
            event_type=event_type,
            correlation_id=correlation_id,
            agent_name=agent_name,
            data=data,
            duration_ms=duration_ms,
            level=level,
        )

        # Add to session if active
        target_session_id = session_id or self.active_session_id
        if target_session_id and target_session_id in self.sessions:
            self.sessions[target_session_id].events.append(event)

        # Log to standard logger
        log_msg = f"[{correlation_id}] {agent_name}.{event_type}: {json.dumps(data)}"
        if duration_ms:
            log_msg += f" (took {duration_ms:.2f}ms)"

        if level == LogLevel.ERROR:
            logger.error(log_msg)
        elif level == LogLevel.WARNING:
            logger.warning(log_msg)
        elif level == LogLevel.DEBUG:
            logger.debug(log_msg)
        else:
            logger.info(log_msg)

        # Notify handlers
        for handler in self._event_handlers:
            try:
                handler(event)
            except Exception as e:
                logger.error(f"Event handler error: {e}")

        return event

    def log_tool_execution(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        result: Dict[str, Any],
        duration_ms: float,
        error: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> ToolExecution:
        """Log a tool execution."""
        execution = ToolExecution(
            tool_name=tool_name,
            arguments=arguments,
            result=result,
            success=error is None and result.get("success", True),
            duration_ms=duration_ms,
            error=error,
        )

        target_session_id = session_id or self.active_session_id
        if target_session_id and target_session_id in self.sessions:
            self.sessions[target_session_id].tool_executions.append(execution)

        self.log_event(
            "tool_executed",
            "tool_handler",
            {
                "tool_name": tool_name,
                "arguments": arguments,
                "result": result,
                "success": execution.success,
                "error": error,
            },
            level=LogLevel.ERROR if error else LogLevel.INFO,
            duration_ms=duration_ms,
            session_id=target_session_id,
        )

        return execution

    def log_error(
        self,
        agent_name: str,
        error_type: str,
        message: str,
        context: Dict[str, Any] = None,
        session_id: Optional[str] = None,
    ):
        """Log an error."""
        error_data = {
            "error_type": error_type,
            "message": message,
            "context": context or {},
            "timestamp": datetime.utcnow().isoformat(),
        }

        target_session_id = session_id or self.active_session_id
        if target_session_id and target_session_id in self.sessions:
            self.sessions[target_session_id].errors.append(error_data)

        self.log_event(
            "error",
            agent_name,
            error_data,
            level=LogLevel.ERROR,
            session_id=target_session_id,
        )

    def log_api_request(
        self,
        agent_name: str,
        url: str,
        method: str,
        payload: Dict[str, Any],
        session_id: Optional[str] = None,
    ):
        """Log an outgoing API request."""
        # Truncate large payloads for logging
        payload_summary = {
            "model": payload.get("model"),
            "message_count": len(payload.get("messages", [])),
            "has_tools": "tools" in payload,
            "tool_count": len(payload.get("tools", [])),
            "stream": payload.get("stream"),
        }

        self.log_event(
            "api_request",
            agent_name,
            {
                "url": url,
                "method": method,
                "payload_summary": payload_summary,
            },
            level=LogLevel.DEBUG,
            session_id=session_id,
        )

    def log_api_response(
        self,
        agent_name: str,
        status_code: int,
        response_summary: Dict[str, Any],
        duration_ms: float,
        session_id: Optional[str] = None,
    ):
        """Log an API response."""
        level = LogLevel.INFO if status_code == 200 else LogLevel.ERROR

        self.log_event(
            "api_response",
            agent_name,
            {
                "status_code": status_code,
                "response_summary": response_summary,
            },
            level=level,
            duration_ms=duration_ms,
            session_id=session_id,
        )

    def record_turn(
        self,
        user_message: str,
        assistant_response: str,
        tool_executions: List[ToolExecution],
        duration_ms: float,
        session_id: Optional[str] = None,
    ) -> ConversationTurn:
        """Record a conversation turn."""
        turn = ConversationTurn(
            turn_id=str(uuid.uuid4())[:8],
            user_message=user_message,
            assistant_response=assistant_response,
            tool_executions=tool_executions,
            duration_ms=duration_ms,
        )

        target_session_id = session_id or self.active_session_id
        if target_session_id and target_session_id in self.sessions:
            self.sessions[target_session_id].turns.append(turn)

        return turn

    def update_metrics(
        self,
        metrics: Dict[str, Any],
        session_id: Optional[str] = None,
    ):
        """Update session metrics."""
        target_session_id = session_id or self.active_session_id
        if target_session_id and target_session_id in self.sessions:
            self.sessions[target_session_id].metrics.update(metrics)

    def get_session_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get a summary of a debug session."""
        session = self.sessions.get(session_id)
        if not session:
            return None

        return {
            "session_id": session.session_id,
            "agent_name": session.agent_name,
            "entrepreneur_id": session.entrepreneur_id,
            "business_plan_id": session.business_plan_id,
            "started_at": session.started_at,
            "event_count": len(session.events),
            "turn_count": len(session.turns),
            "tool_execution_count": len(session.tool_executions),
            "error_count": len(session.errors),
            "metrics": session.metrics,
            "recent_errors": session.errors[-5:] if session.errors else [],
        }

    def get_all_sessions(self) -> List[Dict[str, Any]]:
        """Get summaries of all sessions."""
        return [
            self.get_session_summary(sid)
            for sid in sorted(self.sessions.keys(), key=lambda k: self.sessions[k].started_at, reverse=True)
        ]

    def export_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Export full session data for analysis."""
        session = self.sessions.get(session_id)
        if not session:
            return None

        return {
            "session_id": session.session_id,
            "agent_name": session.agent_name,
            "entrepreneur_id": session.entrepreneur_id,
            "business_plan_id": session.business_plan_id,
            "started_at": session.started_at,
            "events": [e.to_dict() for e in session.events],
            "turns": [asdict(t) for t in session.turns],
            "tool_executions": [asdict(te) for te in session.tool_executions],
            "errors": session.errors,
            "metrics": session.metrics,
        }

    def add_event_handler(self, handler: Callable[[AgentEvent], None]):
        """Add an event handler for real-time monitoring."""
        self._event_handlers.append(handler)

    def remove_event_handler(self, handler: Callable[[AgentEvent], None]):
        """Remove an event handler."""
        if handler in self._event_handlers:
            self._event_handlers.remove(handler)


class ToolTester:
    """
    Test harness for agent tools.
    """

    def __init__(self, debugger: AgentDebugger):
        self.debugger = debugger

    async def test_tool(
        self,
        tool_name: str,
        tool_handler: Callable,
        arguments: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Test a single tool execution."""
        start_time = time.time()

        try:
            result = await tool_handler(arguments)
            duration_ms = (time.time() - start_time) * 1000

            execution = self.debugger.log_tool_execution(
                tool_name=tool_name,
                arguments=arguments,
                result=result,
                duration_ms=duration_ms,
            )

            return {
                "success": execution.success,
                "tool_name": tool_name,
                "arguments": arguments,
                "result": result,
                "duration_ms": duration_ms,
                "context": context,
            }

        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000

            self.debugger.log_tool_execution(
                tool_name=tool_name,
                arguments=arguments,
                result={"error": str(e)},
                duration_ms=duration_ms,
                error=str(e),
            )

            return {
                "success": False,
                "tool_name": tool_name,
                "arguments": arguments,
                "error": str(e),
                "duration_ms": duration_ms,
                "context": context,
            }

    async def test_tool_batch(
        self,
        tests: List[Dict[str, Any]],
        tool_handlers: Dict[str, Callable],
    ) -> List[Dict[str, Any]]:
        """Run multiple tool tests."""
        results = []

        for test in tests:
            tool_name = test.get("tool_name")
            arguments = test.get("arguments", {})
            context = test.get("context")

            if tool_name not in tool_handlers:
                results.append({
                    "success": False,
                    "tool_name": tool_name,
                    "error": f"Unknown tool: {tool_name}",
                })
                continue

            result = await self.test_tool(
                tool_name=tool_name,
                tool_handler=tool_handlers[tool_name],
                arguments=arguments,
                context=context,
            )
            results.append(result)

        return results


class ConversationReplayer:
    """
    Replay conversations for testing and debugging.
    """

    def __init__(self, debugger: AgentDebugger):
        self.debugger = debugger

    async def replay_conversation(
        self,
        conversation_history: List[Dict[str, str]],
        agent_chat_fn: Callable,
        state: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Replay a conversation and compare responses."""
        results = []

        for i, msg in enumerate(conversation_history):
            if msg.get("role") != "user":
                continue

            user_message = msg.get("content", "")
            original_response = None

            # Find the original assistant response
            if i + 1 < len(conversation_history):
                next_msg = conversation_history[i + 1]
                if next_msg.get("role") == "assistant":
                    original_response = next_msg.get("content", "")

            # Replay the message
            start_time = time.time()
            replay_response = ""

            async for token in agent_chat_fn(user_message, state):
                replay_response += token

            duration_ms = (time.time() - start_time) * 1000

            results.append({
                "turn": i // 2 + 1,
                "user_message": user_message,
                "original_response": original_response,
                "replay_response": replay_response,
                "responses_match": original_response == replay_response if original_response else None,
                "duration_ms": duration_ms,
            })

        return results


# Singleton instance
agent_debugger = AgentDebugger()
tool_tester = ToolTester(agent_debugger)
conversation_replayer = ConversationReplayer(agent_debugger)
