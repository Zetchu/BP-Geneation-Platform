"""
Debug API endpoints for agent testing and inspection.

These endpoints allow:
- Testing individual tools
- Inspecting agent state
- Viewing debug sessions
- Replaying conversations
"""

from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel
import logging

from app.services.agent_debugger import agent_debugger, tool_tester
from app.agents.neo4j_agent import neo4j_agent
from app.agents.user_interface_agent import create_user_interface_agent, UIAgentMode

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/debug", tags=["Debug"])


class ToolTestRequest(BaseModel):
    """Request to test a tool."""
    tool_name: str
    arguments: Dict[str, Any]
    entrepreneur_id: Optional[str] = None
    business_plan_id: Optional[str] = None


class BatchToolTestRequest(BaseModel):
    """Request to test multiple tools."""
    tests: List[Dict[str, Any]]
    entrepreneur_id: Optional[str] = None
    business_plan_id: Optional[str] = None


class AgentStateRequest(BaseModel):
    """Request to get/set agent state."""
    entrepreneur_id: str
    business_plan_id: Optional[str] = None
    mode: Optional[str] = None


@router.get("/sessions")
async def list_debug_sessions():
    """List all debug sessions."""
    return {
        "sessions": agent_debugger.get_all_sessions(),
        "active_session_id": agent_debugger.active_session_id,
    }


@router.get("/sessions/{session_id}")
async def get_debug_session(session_id: str):
    """Get a specific debug session."""
    session = agent_debugger.get_session_summary(session_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found",
        )
    return session


@router.get("/sessions/{session_id}/export")
async def export_debug_session(session_id: str):
    """Export full session data."""
    data = agent_debugger.export_session(session_id)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found",
        )
    return data


@router.post("/sessions")
async def create_debug_session(
    agent_name: str = "user_interface",
    entrepreneur_id: Optional[str] = None,
    business_plan_id: Optional[str] = None,
):
    """Create a new debug session."""
    session_id = agent_debugger.create_session(
        agent_name=agent_name,
        entrepreneur_id=entrepreneur_id,
        business_plan_id=business_plan_id,
    )
    return {"session_id": session_id}


@router.post("/tools/test")
async def test_tool(request: ToolTestRequest):
    """Test a single tool execution."""
    # Create agent with context
    agent = create_user_interface_agent()
    agent.set_mode(UIAgentMode.COPILOT)

    # Set context if provided
    if request.entrepreneur_id or request.business_plan_id:
        state = {}
        if request.entrepreneur_id:
            entrepreneur = await neo4j_agent.get_entrepreneur(request.entrepreneur_id)
            if entrepreneur:
                state["entrepreneur_id"] = request.entrepreneur_id
                state["company_name"] = entrepreneur.get("company", "")
                state["industry"] = entrepreneur.get("industry", "")

        if request.business_plan_id:
            bp = await neo4j_agent.get_business_plan(request.business_plan_id)
            if bp:
                state["business_plan_id"] = request.business_plan_id

        agent.update_state_from_dict(state)

    # Check if tool exists
    if request.tool_name not in agent.tool_handlers:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error": f"Unknown tool: {request.tool_name}",
                "available_tools": list(agent.tool_handlers.keys()),
            }
        )

    # Create debug session for this test
    session_id = agent_debugger.create_session(
        agent_name="tool_test",
        entrepreneur_id=request.entrepreneur_id,
        business_plan_id=request.business_plan_id,
    )

    # Test the tool
    result = await tool_tester.test_tool(
        tool_name=request.tool_name,
        tool_handler=agent.tool_handlers[request.tool_name],
        arguments=request.arguments,
        context={
            "entrepreneur_id": request.entrepreneur_id,
            "business_plan_id": request.business_plan_id,
        },
    )

    return {
        **result,
        "debug_session_id": session_id,
    }


@router.post("/tools/test-batch")
async def test_tools_batch(request: BatchToolTestRequest):
    """Test multiple tools."""
    # Create agent with context
    agent = create_user_interface_agent()
    agent.set_mode(UIAgentMode.COPILOT)

    if request.entrepreneur_id or request.business_plan_id:
        state = {}
        if request.entrepreneur_id:
            entrepreneur = await neo4j_agent.get_entrepreneur(request.entrepreneur_id)
            if entrepreneur:
                state["entrepreneur_id"] = request.entrepreneur_id
                state["company_name"] = entrepreneur.get("company", "")
                state["industry"] = entrepreneur.get("industry", "")

        if request.business_plan_id:
            bp = await neo4j_agent.get_business_plan(request.business_plan_id)
            if bp:
                state["business_plan_id"] = request.business_plan_id

        agent.update_state_from_dict(state)

    # Create debug session
    session_id = agent_debugger.create_session(
        agent_name="tool_batch_test",
        entrepreneur_id=request.entrepreneur_id,
        business_plan_id=request.business_plan_id,
    )

    # Run tests
    results = await tool_tester.test_tool_batch(
        tests=request.tests,
        tool_handlers=agent.tool_handlers,
    )

    return {
        "results": results,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r.get("success")),
            "failed": sum(1 for r in results if not r.get("success")),
        },
        "debug_session_id": session_id,
    }


@router.get("/tools")
async def list_available_tools():
    """List all available tools."""
    agent = create_user_interface_agent()

    tools_info = []
    for tool in agent.COPILOT_TOOLS:
        func = tool.get("function", {})
        tools_info.append({
            "name": func.get("name"),
            "description": func.get("description"),
            "parameters": func.get("parameters", {}),
        })

    return {
        "tools": tools_info,
        "tool_names": list(agent.tool_handlers.keys()),
    }


@router.get("/agent/state")
async def get_agent_state(
    entrepreneur_id: Optional[str] = None,
):
    """Get the current state of an agent."""
    from app.api.routes.copilot import _ui_agent_cache

    cache_key = entrepreneur_id or "anonymous"

    if cache_key not in _ui_agent_cache:
        return {
            "exists": False,
            "message": f"No agent found for entrepreneur {entrepreneur_id}",
        }

    agent = _ui_agent_cache[cache_key]
    state = agent.get_state()

    return {
        "exists": True,
        "state": state,
        "mode": agent.mode.value,
        "conversation_history_length": len(agent.conversation_history),
        "bp_context": {
            "entrepreneur_id": agent.bp_context.entrepreneur_id if agent.bp_context else None,
            "business_plan_id": agent.bp_context.business_plan_id if agent.bp_context else None,
            "company_name": agent.bp_context.company_name if agent.bp_context else None,
            "generated_content_keys": list(agent.bp_context.generated_content.keys()) if agent.bp_context else [],
        } if agent.bp_context else None,
    }


@router.post("/agent/reset")
async def reset_agent(entrepreneur_id: Optional[str] = None):
    """Reset an agent's state."""
    from app.api.routes.copilot import _ui_agent_cache

    cache_key = entrepreneur_id or "anonymous"

    if cache_key in _ui_agent_cache:
        del _ui_agent_cache[cache_key]
        return {"success": True, "message": f"Agent for {cache_key} has been reset"}

    return {"success": False, "message": f"No agent found for {cache_key}"}


@router.get("/bp/{bp_id}/sections")
async def get_bp_sections(bp_id: str):
    """Get all sections of a business plan for debugging."""
    bp_structure = await neo4j_agent.get_bp_structure(bp_id)

    if not bp_structure:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Business plan {bp_id} not found",
        )

    sections = []
    for tab in bp_structure.get("tabs", []):
        section = {
            "tab_id": tab.get("id"),
            "name": tab.get("name"),
            "slug": tab.get("slug"),
            "card_count": len(tab.get("cards", [])),
            "cards": [],
        }

        for card in tab.get("cards", []):
            section["cards"].append({
                "id": card.get("id"),
                "title": card.get("title"),
                "content_preview": (card.get("content_md", "")[:200] + "...") if card.get("content_md") else None,
                "content_length": len(card.get("content_md", "")),
            })

        sections.append(section)

    return {
        "business_plan_id": bp_id,
        "title": bp_structure.get("title"),
        "sections": sections,
        "total_cards": sum(s["card_count"] for s in sections),
    }


@router.post("/simulate/message")
async def simulate_message(
    message: str,
    entrepreneur_id: Optional[str] = None,
    business_plan_id: Optional[str] = None,
    stream: bool = False,
):
    """Simulate sending a message to the agent (for testing)."""
    # Create fresh agent
    agent = create_user_interface_agent()
    agent.set_mode(UIAgentMode.COPILOT)

    # Build state
    state = {}
    if entrepreneur_id:
        entrepreneur = await neo4j_agent.get_entrepreneur(entrepreneur_id)
        if entrepreneur:
            state["entrepreneur_id"] = entrepreneur_id
            state["company_name"] = entrepreneur.get("company", "")
            state["industry"] = entrepreneur.get("industry", "")

    if business_plan_id:
        bp = await neo4j_agent.get_business_plan(business_plan_id)
        if bp:
            state["business_plan_id"] = business_plan_id

    agent.update_state_from_dict(state)

    # Create debug session
    session_id = agent_debugger.create_session(
        agent_name="simulate_test",
        entrepreneur_id=entrepreneur_id,
        business_plan_id=business_plan_id,
    )

    # Process message
    response = ""
    async for token in agent.chat(message, state, stream=True):
        response += token

    return {
        "message": message,
        "response": response,
        "agent_state": agent.get_state(),
        "debug_session_id": session_id,
    }


@router.get("/logs/recent")
async def get_recent_logs(limit: int = 50):
    """Get recent debug events."""
    active_session = agent_debugger.get_active_session()
    if not active_session:
        return {"events": [], "message": "No active debug session"}

    events = active_session.events[-limit:]
    return {
        "session_id": active_session.session_id,
        "events": [e.to_dict() for e in events],
        "total_events": len(active_session.events),
    }


@router.get("/health")
async def debug_health():
    """Health check for debug endpoints."""
    return {
        "status": "ok",
        "active_sessions": len(agent_debugger.sessions),
        "active_session_id": agent_debugger.active_session_id,
    }


@router.get("/bp/{bp_id}/export")
async def export_bp(bp_id: str, format: str = "json"):
    """Export full business plan content with all cards and stats.

    Query params:
        format: "json" (default) or "markdown"
    """
    structure = await neo4j_agent.get_bp_structure(bp_id)
    if not structure:
        raise HTTPException(status_code=404, detail=f"Business plan {bp_id} not found")

    sections = []
    total_cards = 0
    total_chars = 0
    sections_with_content = 0

    for tab in structure.get("tabs", []):
        cards = []
        for card in tab.get("cards", []):
            content = card.get("content_md", "") or ""
            cards.append({
                "title": card.get("title", ""),
                "content_md": content,
                "layout": card.get("layout", "full"),
                "char_count": len(content),
            })
            total_chars += len(content)
            total_cards += 1

        sections.append({
            "name": tab.get("name", ""),
            "slug": tab.get("slug", ""),
            "cards": cards,
        })
        if cards:
            sections_with_content += 1

    result = {
        "title": structure.get("title", ""),
        "business_plan_id": bp_id,
        "entrepreneur": structure.get("entrepreneur_name", ""),
        "company": structure.get("company", ""),
        "sections": sections,
        "stats": {
            "total_cards": total_cards,
            "total_chars": total_chars,
            "sections_with_content": sections_with_content,
            "sections_empty": len(sections) - sections_with_content,
        },
    }

    if format == "markdown":
        lines = [f"# {result['title']}\n"]
        for sec in sections:
            lines.append(f"\n---\n\n## {sec['name']}\n")
            if not sec["cards"]:
                lines.append("*No content yet*\n")
            for card in sec["cards"]:
                lines.append(f"\n### {card['title']}\n\n{card['content_md']}\n")
        return PlainTextResponse("\n".join(lines), media_type="text/markdown")

    return result
