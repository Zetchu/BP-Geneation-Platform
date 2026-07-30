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
from app.core.llm_provider import (
    build_chat_model,
    native_search_tools,
    subagents_config,
)

logger = logging.getLogger(__name__)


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
    tools = [*tools, *native_search_tools()]

    checkpointer = MemorySaver()

    agent = create_deep_agent(
        model=build_chat_model("agent"),
        tools=tools,
        system_prompt=system_prompt,
        name="investor-agent",
        debug=settings.debug,
        checkpointer=checkpointer,
        subagents=subagents_config(),
    ).with_config({"recursion_limit": 100})

    logger.info(
        f"Created Investor Deep Agent for investor_id={investor_id}, "
        f"tools={len(tools)}"
    )
    return agent
