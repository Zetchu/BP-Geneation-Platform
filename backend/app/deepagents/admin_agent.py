"""
Admin tag-governance Deep Agent (Kimi 2.6).

Wraps the tagging_service helpers as LangChain tools so the agent can
review the pending-tags queue and decide promote / merge / skip for each.

Triggers (wired in app.api.routes.admin_agent):
  • POST /admin/tag-agent/run — admin clicks "Review pending"
  • on-event when entrepreneur agent calls propose_tag (debounced)
  • scheduled every ADMIN_AGENT_INTERVAL_S (default 1800s)

Uses the same instant-mode constraints as the other Deep Agents.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from deepagents import create_deep_agent

from app.core.config import settings
from app.deepagents.admin_prompts import ADMIN_SYSTEM_PROMPT
from app.services.tagging_service import get_tagging_service

logger = logging.getLogger(__name__)


_DISABLED_SUBAGENT = {
    "name": "general-purpose",
    "description": "DISABLED. Do not call the task tool — handle all work directly.",
    "system_prompt": "Return immediately with: 'task tool is disabled in this app.'",
    "tools": [],
}


def _get_model():
    from langchain.chat_models import init_chat_model

    api_key = settings.deep_agent_api_key or settings.kimi_api_key
    api_base = settings.deep_agent_api_base or settings.kimi_api_base
    if not api_key:
        raise ValueError("No API key configured for admin agent")
    os.environ.setdefault("OPENAI_API_KEY", api_key)
    os.environ.setdefault("OPENAI_API_BASE", api_base)
    return init_chat_model(
        settings.deep_agent_model,
        api_key=api_key,
        base_url=api_base,
        temperature=settings.kimi_chat_temperature,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
    )


def _build_tools() -> list:
    svc = get_tagging_service()

    @tool
    async def list_pending_tags(limit: int = 25) -> str:
        """List pending tags in the review queue, oldest first."""
        rows = await svc.list_pending_tags(limit=limit)
        if not rows:
            return "No pending tags. Queue is empty."
        return f"Pending tags ({len(rows)}):\n" + json.dumps(rows, indent=2)

    @tool
    async def find_master_match(proposed_tag_id: str, top_n: int = 3) -> str:
        """Top-N closest approved master tags (same namespace) for the
        proposed tag, scored by token-Jaccard on value+definition.
        Higher similarity = better merge candidate."""
        rows = await svc.find_master_match_candidates(proposed_tag_id, top_n=top_n)
        if not rows:
            return "No master tags exist in this namespace yet."
        return json.dumps(rows, indent=2)

    @tool
    async def promote_to_master(
        proposed_tag_id: str,
        parent_id: Optional[str] = None,
        reasoning: Optional[str] = None,
    ) -> str:
        """Approve a pending tag. If `parent_id` is given, also place it
        under that parent in the hierarchy."""
        ok = await svc.promote_to_master(
            proposed_tag_id,
            parent_id=parent_id,
            decided_by="admin_agent",
            reasoning=reasoning,
        )
        if not ok:
            return f"❌ Failed to promote {proposed_tag_id} (not found?)."
        msg = f"✅ Promoted {proposed_tag_id}"
        if parent_id:
            msg += f" under parent {parent_id}"
        return msg + "."

    @tool
    async def merge_into_master(
        proposed_tag_id: str,
        target_master_id: str,
        reasoning: Optional[str] = None,
    ) -> str:
        """Mark proposed tag as merged into target. All BP/Card-[:TAGGED]
        edges rewire to the master so search hits land on the canonical
        tag."""
        ok = await svc.merge_into_master(
            proposed_tag_id,
            target_master_id,
            decided_by="admin_agent",
            reasoning=reasoning,
        )
        if not ok:
            return f"❌ Failed to merge {proposed_tag_id} → {target_master_id}."
        return f"✅ Merged {proposed_tag_id} into {target_master_id}."

    @tool
    async def add_hierarchy_edge(child_id: str, parent_id: str) -> str:
        """Add a :CHILD_OF edge (same-namespace, cycle-safe)."""
        ok = await svc.add_hierarchy_edge(child_id, parent_id)
        if not ok:
            return "❌ Failed (different namespaces, cycle, or missing nodes)."
        return f"✅ {child_id} → CHILD_OF → {parent_id}"

    @tool
    async def add_synonym(tag_a_id: str, tag_b_id: str) -> str:
        """Bidirectional synonym link between two approved tags."""
        ok = await svc.add_synonym(tag_a_id, tag_b_id)
        if not ok:
            return "❌ Failed."
        return f"✅ Synonyms: {tag_a_id} ↔ {tag_b_id}"

    return [
        list_pending_tags,
        find_master_match,
        promote_to_master,
        merge_into_master,
        add_hierarchy_edge,
        add_synonym,
    ]


def create_admin_agent():
    tools = _build_tools()
    return create_deep_agent(
        model=_get_model(),
        tools=tools,
        system_prompt=ADMIN_SYSTEM_PROMPT,
        name="admin-tag-agent",
        debug=settings.debug,
        checkpointer=MemorySaver(),
        subagents=[_DISABLED_SUBAGENT],
    ).with_config({"recursion_limit": 100})


async def run_admin_agent_once(max_tags: int = 10) -> Dict[str, Any]:
    """Trigger one batch — agent processes up to `max_tags` pending tags
    and returns a summary of decisions made."""
    agent = create_admin_agent()
    user_message = (
        f"Review the queue of pending tags (up to {max_tags}). "
        "For each: call list_pending_tags, then for each one, "
        "find_master_match, then decide promote / merge / skip and "
        "act. Be terse. Stop after processing the batch."
    )
    config = {"configurable": {"thread_id": "admin-tag-agent"}}
    decisions: List[Dict[str, Any]] = []
    try:
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": user_message}]},
            config=config,
        )
        # The agent's final message describes what it did
        final = result.get("messages", [])[-1] if result.get("messages") else None
        summary = final.content if final and hasattr(final, "content") else "No summary"
        return {"summary": summary, "decisions": decisions, "ran": True}
    except Exception as e:
        logger.error(f"admin agent run failed: {e}", exc_info=True)
        return {"summary": str(e), "decisions": [], "ran": False}
