"""
BP Deep Agent factory.

Creates a configured Deep Agent instance for a given entrepreneur/business plan.
"""

import os
import logging
from typing import Optional, Dict, Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from deepagents import create_deep_agent
from deepagents.backends.protocol import BackendProtocol
from langgraph.checkpoint.memory import MemorySaver

from app.core.llm_provider import (
    build_chat_model,
    get_active_provider,
    native_search_tools,
    subagents_config,
)

from app.core.config import settings
from app.deepagents.neo4j_storage_backend import Neo4jStorageBackend
from app.deepagents.tools import get_all_bp_tools, HITL_TOOL_NAMES
from app.deepagents.prompts import build_system_prompt

logger = logging.getLogger(__name__)


def create_bp_deep_agent(
    bp_id: str,
    entrepreneur_id: str,
    context: Optional[Dict[str, Any]] = None,
    backend: Optional[Neo4jStorageBackend] = None,
) -> CompiledStateGraph:
    """Create a Deep Agent configured for business plan work.

    Args:
        bp_id: Business plan ID (used for the Neo4j storage backend).
        entrepreneur_id: Entrepreneur ID (used for memory scoping).
        context: Optional context dict with company_name, industry, etc.
        backend: Optional pre-created backend (for state sharing with copilot route).

    Returns:
        A compiled Deep Agent graph ready for invocation.
    """
    context = context or {}

    # Create or use provided Neo4j-backed storage
    if backend is None:
        backend = Neo4jStorageBackend(bp_id=bp_id)

    # Build the system prompt with business context
    system_prompt = build_system_prompt(
        company_name=context.get("company", "") or context.get("company_name", ""),
        industry=context.get("industry", ""),
        entrepreneur_name=context.get("entrepreneur_name", "") or context.get("name", ""),
        bp_title=context.get("bp_title", ""),
        bp_id=bp_id,
        allow_subagents=get_active_provider().supports_dynamic_subagents,
    )

    # Get all custom tools — pass backend (HITL state) and bp_id (data room scope)
    tools = get_all_bp_tools(backend=backend, bp_id=bp_id)

    # Append the provider's native-search tool(s): the `$web_search` shim for
    # Kimi, nothing for GLM (Tavily is exposed as the fallback instead).
    tools = [*tools, *native_search_tools()]

    # Checkpointer is required for multi-turn conversations and HITL interrupts.
    checkpointer = MemorySaver()

    # Create the Deep Agent
    # HITL tools (ask_user_choice, confirm_action, confirm_assumptions) execute
    # on the backend and return instructions for the agent to wait for user input.
    # CopilotKit renders interactive UI for these tools via AG-UI TOOL_CALL events.
    agent = create_deep_agent(
        model=build_chat_model("agent"),
        tools=tools,
        system_prompt=system_prompt,
        backend=backend,
        name="bp-agent",
        debug=settings.debug,
        checkpointer=checkpointer,
        # Provider-gated: disabling stub for Kimi, real general-purpose
        # subagent for GLM (re-enables dynamic LangGraph planning).
        subagents=subagents_config(),
    ).with_config(
        # Kimi batches many tool calls per LLM response. Each call = 1 recursion step.
        # Normal: ~20 steps. Kimi batching: up to 100+ blocked HITL calls.
        # Set high enough to not hit, but low enough to prevent true infinite loops.
        {"recursion_limit": 200}
    )

    logger.info(
        f"Created BP Deep Agent for bp_id={bp_id}, "
        f"entrepreneur_id={entrepreneur_id}, "
        f"tools={len(tools)}"
    )

    return agent
