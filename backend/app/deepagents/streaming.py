"""
AG-UI Streaming Bridge for Deep Agents.

Translates Deep Agent output into CopilotKit AG-UI SSE events.
Emits TOOL_CALL events for HITL tools so CopilotKit can render interactive UI.
"""

import json
import logging
import uuid
from typing import AsyncIterator, Dict, Any, Optional, List

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph

from app.deepagents.tools import HITL_TOOL_NAMES

logger = logging.getLogger(__name__)


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _extract_ai_messages(chunk: dict) -> List[AIMessage]:
    """Extract AIMessage instances from an astream update chunk.

    Default astream yields dicts like:
      {"model": {"messages": [AIMessage(...)]}}
      {"PatchToolCallsMiddleware.before_agent": {"messages": Overwrite(...)}}
    """
    results = []
    for node_name, update in chunk.items():
        if not isinstance(update, dict):
            continue
        msgs = update.get("messages", [])
        if not isinstance(msgs, list):
            msgs = [msgs]
        for m in msgs:
            if isinstance(m, AIMessage):
                results.append(m)
    return results


async def deep_agent_to_agui_stream(
    agent: CompiledStateGraph,
    user_message: Optional[str],
    message_id: str,
    thread_id: str,
    run_id: str,
    config: Optional[Dict[str, Any]] = None,
    resume_tool_results: Optional[str] = None,
) -> AsyncIterator[str]:
    """Stream Deep Agent events as AG-UI SSE events."""
    graph_config = config or {}
    if "configurable" not in graph_config:
        graph_config["configurable"] = {}
    if "thread_id" not in graph_config["configurable"]:
        graph_config["configurable"]["thread_id"] = thread_id

    # Build input
    if resume_tool_results is not None:
        from langgraph.types import Command
        input_data = Command(resume=resume_tool_results)
    elif user_message is not None:
        input_data = {"messages": [HumanMessage(content=user_message)]}
    else:
        input_data = None

    seen_tool_calls = set()
    seen_message_ids = set()
    STATUS = {
        "conduct_market_research": "🔍 Researching market...",
        "research_competitors": "🔍 Researching competitors...",
        "research_pricing": "🔍 Researching pricing...",
        "extract_from_documents": "📄 Reading documents...",
        "build_methodology": "📊 Building financial methodology...",
        "review_methodology": "📋 Reviewing methodology...",
        "review_excel": "📋 Reviewing Excel model...",
        "generate_excel_model": "📊 Generating Excel model...",
        "list_data_room": "📁 Checking data room...",
        "save_to_data_room": "💾 Saving to data room...",
        "update_data_room_file": "✏️ Updating data room file...",
        "read_data_room_file": "📖 Reading data room file...",
        "create_data_room_folder": "📁 Creating folder...",
        "delete_card": "🗑️ Deleting card...",
        "validate_financial_consistency": "✅ Checking financial consistency...",
    }

    try:
        async for chunk in agent.astream(input_data, config=graph_config):
            if not isinstance(chunk, dict):
                continue

            for msg in _extract_ai_messages(chunk):
                msg_id = getattr(msg, "id", None)
                if msg_id and msg_id in seen_message_ids:
                    continue
                if msg_id:
                    seen_message_ids.add(msg_id)

                # Emit non-HITL tool calls as status messages (HITL is emitted
                # post-stream from the interrupt state — see below).
                for tc in msg.tool_calls or []:
                    tc_id = tc.get("id", "")
                    if not tc_id or tc_id in seen_tool_calls:
                        continue
                    seen_tool_calls.add(tc_id)
                    tool_name = tc.get("name", "unknown")
                    if tool_name in HITL_TOOL_NAMES or tool_name == "write_todos":
                        continue
                    label = STATUS.get(tool_name, f"Working on `{tool_name}`...")
                    yield _sse({
                        "type": "TEXT_MESSAGE_CONTENT",
                        "messageId": message_id,
                        "delta": f"\n> {label}\n",
                        "threadId": thread_id,
                    })

                # Plain assistant text
                if msg.content and isinstance(msg.content, str) and not msg.tool_calls:
                    yield _sse({
                        "type": "TEXT_MESSAGE_CONTENT",
                        "messageId": message_id,
                        "delta": msg.content,
                        "threadId": thread_id,
                    })

        # After the stream ends, check for a pending interrupt (HITL tool paused the graph).
        async for sse_evt in _emit_pending_interrupts(agent, graph_config, message_id, thread_id):
            yield sse_evt

    except Exception as e:
        logger.error(f"Deep Agent streaming error: {e}", exc_info=True)
        yield _sse({
            "type": "TEXT_MESSAGE_CONTENT",
            "messageId": message_id,
            "delta": f"\n\nError during processing: {e}",
            "threadId": thread_id,
        })


async def _emit_pending_interrupts(
    agent: CompiledStateGraph,
    config: dict,
    message_id: str,
    thread_id: str,
) -> AsyncIterator[str]:
    """If the graph is suspended on a HITL interrupt, emit it as a TOOL_CALL event.

    This makes the widget render the options / approval / assumption UI, and the
    frontend's `respond()` will resume the graph on the next request.
    """
    try:
        state = agent.get_state(config)
    except Exception as e:
        logger.warning(f"Could not read state for interrupt check: {e}")
        return

    interrupts = []
    if state is not None:
        # langgraph 1.x exposes interrupts on the state snapshot
        raw = getattr(state, "interrupts", None) or getattr(state, "tasks", None) or []
        if raw:
            # state.tasks is a list of PregelTask; each .interrupts is a list of Interrupt
            for item in raw:
                item_interrupts = getattr(item, "interrupts", None)
                if item_interrupts:
                    interrupts.extend(item_interrupts)
                elif hasattr(item, "value"):
                    interrupts.append(item)

    for intr in interrupts:
        value = getattr(intr, "value", None)
        if not isinstance(value, dict):
            continue
        kind = value.get("kind")
        if kind not in HITL_TOOL_NAMES:
            continue

        tc_id = getattr(intr, "id", None) or str(uuid.uuid4())
        args = {k: v for k, v in value.items() if k != "kind"}

        yield _sse({
            "type": "TOOL_CALL_START",
            "toolCallId": tc_id,
            "toolCallName": kind,
            "parentMessageId": message_id,
            "threadId": thread_id,
        })
        yield _sse({
            "type": "TOOL_CALL_ARGS",
            "toolCallId": tc_id,
            "delta": json.dumps(args),
            "threadId": thread_id,
        })
        yield _sse({
            "type": "TOOL_CALL_END",
            "toolCallId": tc_id,
            "threadId": thread_id,
        })
        # Only emit the first interrupt (frontend renders one UI at a time)
        break


async def check_interrupt_state(agent: CompiledStateGraph, config: dict) -> Optional[dict]:
    """Check if the agent has a pending interrupt."""
    try:
        state = agent.get_state(config)
        if state and state.next:
            return {"pending_nodes": list(state.next)}
    except Exception:
        pass
    return None
