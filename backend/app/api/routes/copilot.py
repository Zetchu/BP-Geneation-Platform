"""
CopilotKit Runtime API endpoint.

Uses Deep Agents for conversational AI and business plan generation.
The Deep Agent handles both chat and generation natively via its planning middleware.
"""

from typing import Optional
from fastapi import APIRouter, Request, HTTPException, status
from fastapi.responses import StreamingResponse, JSONResponse
import json
import logging
import uuid
import time

import asyncio
from app.agents.neo4j_agent import neo4j_agent
from app.services.conversation_service import conversation_service
from app.services.investor_service import get_investor_service
from app.skills import get_skill_registry
from app.deepagents.bp_agent import create_bp_deep_agent
from app.deepagents.investor_agent import create_investor_deep_agent
from app.deepagents.streaming import deep_agent_to_agui_stream, check_interrupt_state

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/copilot", tags=["CopilotKit"])

# Deep Agent cache (per entrepreneur+bp) with TTL tracking
# Structure: {cache_key: {"agent": agent, "context": dict, "last_access": timestamp}}
_agent_cache: dict = {}
_AGENT_CACHE_MAX = 20       # max cached agents
_AGENT_CACHE_TTL = 600      # evict after 10 minutes of inactivity


def _evict_stale_agents() -> None:
    """Remove agents that haven't been accessed recently.

    Always drops entries older than TTL, then enforces max size by LRU.
    """
    now = time.monotonic()
    stale_keys = [
        k for k, v in _agent_cache.items()
        if now - v["last_access"] > _AGENT_CACHE_TTL
    ]
    for k in stale_keys:
        del _agent_cache[k]
        logger.info(f"Evicted stale agent cache entry: {k}")
    # Enforce max size by LRU
    if len(_agent_cache) > _AGENT_CACHE_MAX:
        by_age = sorted(_agent_cache.items(), key=lambda kv: kv[1]["last_access"])
        for k, _ in by_age[:len(_agent_cache) - _AGENT_CACHE_MAX]:
            del _agent_cache[k]
            logger.info(f"Evicted LRU agent cache entry: {k}")


async def _with_keepalive(stream, interval: float = 8.0):
    """Wrap an async generator with SSE keepalive comments.

    Sends ': keepalive\\n\\n' every `interval` seconds when the underlying
    stream hasn't yielded. Prevents SSE connection drops during long
    agent processing (Kimi API calls can take 15-30s per tool).
    """
    queue: asyncio.Queue = asyncio.Queue()
    done = False

    async def _producer():
        nonlocal done
        try:
            async for item in stream:
                await queue.put(item)
        except Exception as e:
            await queue.put(e)
        finally:
            done = True
            await queue.put(None)  # sentinel

    producer = asyncio.create_task(_producer())

    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue

            if item is None:
                break
            if isinstance(item, Exception):
                break
            yield item
    finally:
        producer.cancel()
        try:
            await producer
        except asyncio.CancelledError:
            pass


@router.get("/runtime/info")
@router.post("/runtime/info")
async def copilot_runtime_info(request: Request):
    """
    CopilotKit runtime info endpoint.
    Returns information about available agents.
    """
    accept_header = request.headers.get("Accept", "")
    if "text/html" in accept_header:
        return JSONResponse({
            "status": "ok",
            "message": "BP Agent Studio CopilotKit Runtime",
            "version": "1.0.0"
        })

    return {
        "version": "1.0",
        "sdkVersion": "0.1.77",
        "agents": {
            "default": {
                "name": "default",
                "description": "AI assistant for building business plans",
                "nodes": ["chat"],
            },
            "bp_agent": {
                "name": "bp_agent",
                "description": "Business Plan AI Assistant",
                "nodes": ["chat", "generate"],
            }
        },
        "actions": {
            "update_section": {
                "name": "update_section",
                "description": "Update a section of the business plan",
                "parameters": [
                    {
                        "name": "section_slug",
                        "type": "string",
                        "description": "The section to update",
                        "required": True,
                    },
                    {
                        "name": "content",
                        "type": "string",
                        "description": "The new content for the section",
                        "required": True,
                    }
                ],
            },
        },
    }


@router.get("/runtime")
async def copilot_runtime_get(request: Request):
    """CopilotKit runtime GET endpoint - returns info."""
    return await copilot_runtime_info(request)


@router.post("/runtime")
async def copilot_runtime(request: Request):
    """
    CopilotKit runtime endpoint.
    Handles chat messages and actions.
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON body",
        )

    messages = body.get("messages", [])
    frontend_state = body.get("state", {})
    action = body.get("action")
    properties = body.get("properties", {})

    # Log request for debugging HITL flow
    logger.info(f"Request keys: {list(body.keys())}")
    if messages:
        for m in messages[-3:]:
            role = m.get("role", "?")
            content = m.get("content", "")
            content_preview = content[:80] if isinstance(content, str) else str(content)[:80]
            logger.info(f"  msg[{role}]: {content_preview}")

    # Merge properties into state
    state = {**frontend_state, **properties}

    # Get actor type, entrepreneur/investor IDs, BP, and conversation IDs from headers or state.
    # actor_type defaults to entrepreneur for backwards compatibility with the existing flow.
    actor_type = (
        request.headers.get("X-Actor-Type")
        or state.get("actor_type")
        or "entrepreneur"
    ).lower()
    entrepreneur_id = request.headers.get("X-Entrepreneur-Id") or state.get("entrepreneur_id")
    investor_id = request.headers.get("X-Investor-Id") or state.get("investor_id")
    bp_id = request.headers.get("X-Business-Plan-Id") or state.get("business_plan_id")
    conversation_id = request.headers.get("X-Conversation-Id") or state.get("conversation_id")

    # Identity hardening: for JWT-authenticated callers, the session — not the
    # spoofable header — decides WHO is chatting. Service-auth callers (dev
    # scripts, test harnesses) keep header-derived identity. Auth failures
    # happen HERE, before the SSE stream starts.
    from app.core.auth_dependencies import current_user as _current_user

    user = await _current_user(request)
    if user.auth_mode == "jwt" and not user.is_admin:
        if user.is_investor:
            actor_type = "investor"
            investor_id = user.profile_id
        elif user.is_entrepreneur:
            actor_type = "entrepreneur"
            entrepreneur_id = user.profile_id

    logger.info(
        f"Headers - actor={actor_type} entrepreneur={request.headers.get('X-Entrepreneur-Id')} "
        f"investor={request.headers.get('X-Investor-Id')} bp={request.headers.get('X-Business-Plan-Id')} "
        f"conv={request.headers.get('X-Conversation-Id')}"
    )

    # Build context from Neo4j based on actor
    if actor_type == "investor" and investor_id:
        inv = await get_investor_service().get_investor(investor_id)
        if inv:
            state["investor_id"] = investor_id
            state["investor_name"] = inv.get("name", "")
            state["firm"] = inv.get("firm", "")
            state["thesis_md"] = inv.get("thesis_md", "")
        if bp_id:
            bp = await neo4j_agent.get_business_plan(bp_id)
            if bp:
                state["business_plan_id"] = bp_id
                state["bp_title"] = bp.get("title", "")
                state["company_name"] = bp.get("company", "")
                # entrepreneur_name only known if BP join included it
                state["entrepreneur_name"] = bp.get("entrepreneur_name", "") or state.get("entrepreneur_name", "")
    else:
        if entrepreneur_id:
            entrepreneur = await neo4j_agent.get_entrepreneur(entrepreneur_id)
            if entrepreneur:
                state["entrepreneur_id"] = entrepreneur_id
                state["company_name"] = entrepreneur.get("company", "")
                state["industry"] = entrepreneur.get("industry", "")

        if bp_id:
            bp = await neo4j_agent.get_business_plan(bp_id)
            if bp:
                state["business_plan_id"] = bp_id
                if not state.get("company_name"):
                    state["company_name"] = bp.get("company", "")

    state["actor_type"] = actor_type

    # Handle action execution
    if action:
        return await handle_action(action, state)

    # Chat message handling with streaming + keepalive
    if messages:
        return StreamingResponse(
            _with_keepalive(stream_response(
                messages, state, entrepreneur_id, conversation_id,
                actor_type=actor_type, investor_id=investor_id,
            )),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return JSONResponse({"state": state})


async def stream_response(
    messages: list,
    state: dict,
    entrepreneur_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    actor_type: str = "entrepreneur",
    investor_id: Optional[str] = None,
):
    """
    Stream AI response for CopilotKit using AG-UI protocol.

    Uses Deep Agent for both chat and generation — the agent decides
    how to handle the request via its planning middleware.
    """
    run_id = str(uuid.uuid4())
    message_id = str(uuid.uuid4())
    bp_id = state.get("business_plan_id")
    is_investor = actor_type == "investor"

    # Resolve conversation — reuse existing if possible, only create if truly new
    effective_conversation_id = conversation_id

    # Cache key forks by actor so investor and entrepreneur agents don't collide
    if is_investor:
        cache_key = f"investor:{investor_id or 'anon'}:{bp_id or 'no-bp'}"
    else:
        cache_key = f"{entrepreneur_id or 'anon'}:{bp_id or 'no-bp'}"
    cached_entry = _agent_cache.get(cache_key)
    if not effective_conversation_id and cached_entry and cached_entry.get("conversation_id"):
        effective_conversation_id = cached_entry["conversation_id"]
        logger.info(f"Reusing cached conversation: {effective_conversation_id}")

    # Conversation persistence is entrepreneur-only for v1 — the investor flow
    # keeps its turn history in the LangGraph checkpointer.
    if not is_investor and not effective_conversation_id and entrepreneur_id:
        conv = await conversation_service.create_conversation(entrepreneur_id, business_plan_id=bp_id)
        if conv:
            effective_conversation_id = conv["id"]

    thread_id = (
        effective_conversation_id
        or (investor_id if is_investor else entrepreneur_id)
        or run_id
    )

    # Get the last user input — could be a user message OR a tool result
    # (CopilotKit sends HITL responses as role:"tool" messages)
    user_message = ""
    for msg in reversed(messages):
        role = msg.get("role", "")
        if role == "tool":
            # HITL response — user clicked an option in renderAndWaitForResponse
            content = msg.get("content", "")
            if content:
                user_message = content
                logger.info(f"HITL response detected: {content[:80]}")
                break
        elif role == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        user_message = part.get("text", "")
                        break
            else:
                user_message = content
            break

    # Send RUN_STARTED event
    yield f"data: {json.dumps({'type': 'RUN_STARTED', 'runId': run_id, 'threadId': thread_id})}\n\n"

    if not user_message:
        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_START', 'messageId': message_id, 'role': 'assistant', 'threadId': thread_id})}\n\n"
        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_CONTENT', 'messageId': message_id, 'delta': 'No message received', 'threadId': thread_id})}\n\n"
        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_END', 'messageId': message_id, 'threadId': thread_id})}\n\n"
        yield f"data: {json.dumps({'type': 'RUN_FINISHED', 'runId': run_id, 'threadId': thread_id})}\n\n"
        return

    yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_START', 'messageId': message_id, 'role': 'assistant', 'threadId': thread_id})}\n\n"

    try:
        # Get or create Deep Agent (forked by actor_type)
        if is_investor:
            agent, backend = _get_investor_agent(investor_id, bp_id, state)
        else:
            agent, backend = _get_deep_agent(entrepreneur_id, bp_id, state, effective_conversation_id)
        if backend is not None:
            backend.reset_turn_counter()  # Reset per-turn limits (entrepreneur backend only)
        graph_config = {"configurable": {"thread_id": thread_id}}

        # Save user message to Neo4j (entrepreneur side only — see persistence note above)
        if effective_conversation_id:
            await conversation_service.add_message(
                effective_conversation_id, "user", user_message
            )

        # Check if agent has a pending HITL interrupt — resume with user's response
        resume_results = None
        interrupt_info = await check_interrupt_state(agent, graph_config)
        if interrupt_info:
            logger.info(f"Resuming from interrupt: {interrupt_info}")
            # User's message is the response to the HITL tool call
            resume_results = user_message

        # Stream Deep Agent response
        full_response = ""
        async for event_str in deep_agent_to_agui_stream(
            agent=agent,
            user_message=user_message if not resume_results else None,
            message_id=message_id,
            thread_id=thread_id,
            run_id=run_id,
            config=graph_config,
            resume_tool_results=resume_results,
        ):
            # Capture text for conversation persistence
            try:
                line = event_str.strip()
                if line.startswith("data: "):
                    evt = json.loads(line[6:])
                    if evt.get("type") == "TEXT_MESSAGE_CONTENT":
                        full_response += evt.get("delta", "")
            except (json.JSONDecodeError, KeyError):
                pass
            yield event_str

        # Save conversation_id in cache for reuse on follow-up turns
        if effective_conversation_id and cached_entry:
            cached_entry["conversation_id"] = effective_conversation_id

        # Save assistant response to Neo4j
        if effective_conversation_id and full_response:
            await conversation_service.add_message(
                effective_conversation_id, "assistant", full_response
            )

        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_END', 'messageId': message_id, 'threadId': thread_id})}\n\n"

        # State snapshot
        state_snapshot = {
            "conversation_id": effective_conversation_id,
            "business_plan_id": bp_id,
            "actor_type": actor_type,
            "entrepreneur_id": entrepreneur_id,
            "investor_id": investor_id,
        }
        yield f"data: {json.dumps({'type': 'STATE_SNAPSHOT', 'snapshot': state_snapshot, 'threadId': thread_id})}\n\n"

        yield f"data: {json.dumps({'type': 'RUN_FINISHED', 'runId': run_id, 'threadId': thread_id})}\n\n"

    except Exception as e:
        logger.error(f"Stream error: {e}", exc_info=True)
        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_END', 'messageId': message_id, 'threadId': thread_id})}\n\n"
        yield f"data: {json.dumps({'type': 'RUN_ERROR', 'runId': run_id, 'message': str(e), 'threadId': thread_id})}\n\n"


def _get_deep_agent(
    entrepreneur_id: Optional[str],
    bp_id: Optional[str],
    state: dict,
    conversation_id: Optional[str] = None,
):
    """Get or create a cached Deep Agent + backend for the entrepreneur/BP pair.

    Agents are cached per entrepreneur+BP. Each cache entry has a fresh MemorySaver.
    The TTL (10min) ensures state doesn't accumulate indefinitely across sessions.
    """
    from app.deepagents.neo4j_storage_backend import Neo4jStorageBackend

    cache_key = f"{entrepreneur_id or 'anon'}:{bp_id or 'no-bp'}"

    _evict_stale_agents()

    entry = _agent_cache.get(cache_key)
    if entry is not None:
        entry["last_access"] = time.monotonic()
        return entry["agent"], entry["backend"]

    # Fresh backend with clean guard state for this conversation
    backend = Neo4jStorageBackend(bp_id=bp_id or "")

    context = {
        "company": state.get("company_name", ""),
        "industry": state.get("industry", ""),
        "entrepreneur_name": state.get("entrepreneur_name", ""),
        "bp_title": state.get("bp_title", ""),
    }

    agent = create_bp_deep_agent(
        bp_id=bp_id or "",
        entrepreneur_id=entrepreneur_id or "",
        context=context,
        backend=backend,
    )

    _agent_cache[cache_key] = {
        "agent": agent,
        "backend": backend,
        "context": context,
        "last_access": time.monotonic(),
    }

    return agent, backend


def _get_investor_agent(
    investor_id: Optional[str],
    bp_id: Optional[str],
    state: dict,
):
    """Get or create a cached investor Deep Agent.

    Returns (agent, None) — investor agent has no Neo4j storage backend
    because the investor doesn't author cards.
    """
    cache_key = f"investor:{investor_id or 'anon'}:{bp_id or 'no-bp'}"

    _evict_stale_agents()

    entry = _agent_cache.get(cache_key)
    if entry is not None:
        entry["last_access"] = time.monotonic()
        return entry["agent"], entry.get("backend")

    context = {
        "investor_name": state.get("investor_name", ""),
        "firm": state.get("firm", ""),
        "thesis_md": state.get("thesis_md", ""),
        "bp_id": bp_id or "",
        "bp_title": state.get("bp_title", ""),
        "entrepreneur_name": state.get("entrepreneur_name", ""),
        "company": state.get("company_name", ""),
    }

    agent = create_investor_deep_agent(
        investor_id=investor_id or "",
        context=context,
    )

    _agent_cache[cache_key] = {
        "agent": agent,
        "backend": None,
        "context": context,
        "last_access": time.monotonic(),
    }

    return agent, None


async def handle_action(action: dict, state: dict) -> JSONResponse:
    """Handle CopilotKit action execution via the skills registry."""
    action_name = action.get("name")
    action_args = action.get("arguments", {})

    registry = get_skill_registry()

    if action_name == "update_section":
        bp_id = state.get("business_plan_id")
        section_slug = action_args.get("section_slug")
        content = action_args.get("content")

        if not bp_id or not section_slug or not content:
            return JSONResponse({
                "success": False,
                "error": "Missing required parameters: business_plan_id, section_slug, content",
            }, status_code=400)

        try:
            result = await registry.execute_tool(
                "update_section",
                bp_id=bp_id,
                section_slug=section_slug,
                content=content,
            )

            if result.success:
                return JSONResponse({
                    "success": True,
                    "result": f"Section '{section_slug}' updated successfully",
                    "state": {"last_updated_section": section_slug},
                })
            else:
                return JSONResponse({
                    "success": False,
                    "error": result.message,
                })

        except Exception as e:
            logger.error(f"Error updating section: {e}")
            return JSONResponse({
                "success": False,
                "error": str(e),
            }, status_code=500)

    # Try to route to a skill tool directly
    skill = registry.get_skill_for_tool(action_name)
    if skill:
        try:
            result = await registry.execute_tool(action_name, **action_args)
            return JSONResponse({
                "success": result.success,
                "result": result.message,
                "data": result.data,
            })
        except Exception as e:
            return JSONResponse({"success": False, "error": str(e)}, status_code=500)

    return JSONResponse({
        "success": False,
        "error": f"Unknown action: {action_name}",
    }, status_code=404)
