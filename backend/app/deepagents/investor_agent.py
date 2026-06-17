"""
Investor Deep Agent factory.

Mirrors `bp_agent.py` (entrepreneur side) but for the investor persona:
- Different system prompt (`investor_prompts.py`).
- Different toolbelt (`investor_tools.py`) — read-only on BPs, no editing.
- No Neo4j storage backend (the investor doesn't author cards).

Caching strategy is owned by the copilot route (per investor + bp pair).
"""

from __future__ import annotations

import logging
import os
from typing import Optional, Dict, Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.memory import MemorySaver

from deepagents import create_deep_agent

from app.core.config import settings
from app.deepagents.investor_prompts import build_investor_system_prompt
from app.deepagents.investor_tools import build_investor_tools
from app.deepagents.kimi_chat import KimiChatOpenAI
from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM

logger = logging.getLogger(__name__)


_DISABLED_SUBAGENT = {
    "name": "general-purpose",
    "description": "DISABLED. Do not call the task tool — handle all work directly.",
    "system_prompt": (
        "Return immediately with: 'task tool is disabled in this app. "
        "The main agent should handle work directly.'"
    ),
    "tools": [],
}


def _get_model() -> BaseChatModel:
    """Resolve the LLM model. Same pattern as bp_agent.py."""
    api_key = settings.deep_agent_api_key or settings.kimi_api_key
    api_base = settings.deep_agent_api_base or settings.kimi_api_base
    if not api_key:
        raise ValueError(
            "No API key configured. Set DEEP_AGENT_API_KEY or KIMI_API_KEY in .env"
        )
    os.environ.setdefault("OPENAI_API_KEY", api_key)
    os.environ.setdefault("OPENAI_API_BASE", api_base)
    model_id = settings.deep_agent_model.split(":", 1)[-1]
    return KimiChatOpenAI(
        model=model_id,
        api_key=api_key,
        base_url=api_base,
        temperature=settings.kimi_chat_temperature,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
        enable_native_search=settings.use_kimi_native_search,
    )


def create_investor_deep_agent(
    investor_id: str,
    context: Optional[Dict[str, Any]] = None,
) -> CompiledStateGraph:
    """Create a Deep Agent configured for an investor.

    Args:
        investor_id: ID of the :Investor node — used to scope read tools.
        context: Optional dict with investor_name, firm, thesis_md, and
            (when a BP is open) bp_id, bp_title, entrepreneur_name, company.
    """
    context = context or {}
    system_prompt = build_investor_system_prompt(
        investor_name=context.get("investor_name", ""),
        firm=context.get("firm", ""),
        thesis_md=context.get("thesis_md", ""),
        bp_id=context.get("bp_id", ""),
        bp_title=context.get("bp_title", ""),
        entrepreneur_name=context.get("entrepreneur_name", ""),
        company=context.get("company", ""),
    )

    tools = build_investor_tools(investor_id=investor_id)
    if settings.use_kimi_native_search:
        tools = [*tools, NATIVE_WEB_SEARCH_SHIM]

    checkpointer = MemorySaver()

    agent = create_deep_agent(
        model=_get_model(),
        tools=tools,
        system_prompt=system_prompt,
        name="investor-agent",
        debug=settings.debug,
        checkpointer=checkpointer,
        subagents=[_DISABLED_SUBAGENT],
    ).with_config({"recursion_limit": 100})

    logger.info(
        f"Created Investor Deep Agent for investor_id={investor_id}, "
        f"tools={len(tools)}"
    )
    return agent
