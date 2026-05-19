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

from app.deepagents.kimi_chat import KimiChatOpenAI
from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM

# Override the default general-purpose subagent with a stub that refuses to run.
# This effectively disables the `task` tool, which spawns long-running subagents
# that hang the conversation (5+ minute Kimi API chains).
_DISABLED_SUBAGENT = {
    "name": "general-purpose",
    "description": "DISABLED. Do not call the task tool — handle all work directly.",
    "system_prompt": "Return immediately with: 'task tool is disabled in this app. The main agent should handle work directly.'",
    "tools": [],
}

from app.core.config import settings
from app.deepagents.neo4j_storage_backend import Neo4jStorageBackend
from app.deepagents.tools import get_all_bp_tools, HITL_TOOL_NAMES
from app.deepagents.prompts import build_system_prompt

logger = logging.getLogger(__name__)


def _get_model() -> BaseChatModel:
    """Resolve the LLM model for the Deep Agent.

    Uses Kimi K2.6 via OpenAI-compatible API. When
    `settings.use_kimi_native_search` is on, returns `KimiChatOpenAI`,
    which injects the `$web_search` builtin into the request payload.
    """
    api_key = settings.deep_agent_api_key or settings.kimi_api_key
    api_base = settings.deep_agent_api_base or settings.kimi_api_base

    if not api_key:
        raise ValueError(
            "No API key configured. Set DEEP_AGENT_API_KEY or KIMI_API_KEY in .env"
        )

    os.environ.setdefault("OPENAI_API_KEY", api_key)
    os.environ.setdefault("OPENAI_API_BASE", api_base)

    # Strip the "openai:" prefix; ChatOpenAI takes the bare model id.
    model_id = settings.deep_agent_model.split(":", 1)[-1]

    try:
        model = KimiChatOpenAI(
            model=model_id,
            api_key=api_key,
            base_url=api_base,
            temperature=settings.kimi_chat_temperature,
            extra_body={"thinking": {"type": "disabled"}},
            parallel_tool_calls=False,
            enable_native_search=settings.use_kimi_native_search,
        )
        logger.info(
            "Deep Agent model initialised: %s (native_search=%s)",
            model_id, settings.use_kimi_native_search,
        )
        return model
    except Exception as e:
        logger.error(f"Failed to init model '{model_id}': {e}")
        raise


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
    )

    # Get all custom tools — pass backend (HITL state) and bp_id (data room scope)
    tools = get_all_bp_tools(backend=backend, bp_id=bp_id)

    # Append the $web_search shim so LangChain's tool router can resolve
    # the tool_calls Moonshot returns when Kimi uses its native search.
    if settings.use_kimi_native_search:
        tools = [*tools, NATIVE_WEB_SEARCH_SHIM]

    # Checkpointer is required for multi-turn conversations and HITL interrupts.
    checkpointer = MemorySaver()

    # Create the Deep Agent
    # HITL tools (ask_user_choice, confirm_action, confirm_assumptions) execute
    # on the backend and return instructions for the agent to wait for user input.
    # CopilotKit renders interactive UI for these tools via AG-UI TOOL_CALL events.
    agent = create_deep_agent(
        model=_get_model(),
        tools=tools,
        system_prompt=system_prompt,
        backend=backend,
        name="bp-agent",
        debug=settings.debug,
        checkpointer=checkpointer,
        # Override the default general-purpose subagent so `task` tool is a no-op
        subagents=[_DISABLED_SUBAGENT],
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
