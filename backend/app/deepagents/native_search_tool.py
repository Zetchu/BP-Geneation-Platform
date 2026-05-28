"""
$web_search shim tool for Deep Agents.

When the agent runs against Kimi via `KimiChatOpenAI`, Moonshot's server
recognises Kimi's `$web_search` builtin and returns a `tool_calls` entry
whose name is `$web_search`. LangChain's tool router then looks up a tool
by that name in the agent's tool list — if it can't find one, the router
crashes the conversation.

This shim provides exactly that tool. Its job is trivial: echo the
arguments back as a JSON string. Moonshot uses that echoed payload as
its signal to actually perform the web search server-side, then returns
real snippets in the *next* assistant turn. The shim itself never makes
any network call.

We subclass `BaseTool` directly (rather than `@tool`) because `@tool`'s
name validation rejects identifiers starting with `$`.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain_core.tools import BaseTool

logger = logging.getLogger(__name__)


class NativeWebSearchShim(BaseTool):
    """No-op shim for Kimi's server-side `$web_search` builtin.

    Lives in the agent's tool list so LangChain's tool router can resolve
    `tool_calls[0].name == "$web_search"`. The handler echoes the args
    back as a JSON string — Moonshot does the actual search.
    """

    name: str = "$web_search"
    description: str = (
        "Native web search. Use this whenever you need fresh, factual "
        "information from the web (competitor names, market sizes, recent "
        "events, public companies, current prices). Always cite the URLs "
        "from the returned snippets when you write the answer. Prefer "
        "this over `search_web` / `search_competitors` — those are "
        "fallbacks for when this is unavailable."
    )

    # Moonshot returns a `usage.total_tokens` field on every search; the
    # value is the size of the search content the server retrieved. Below
    # this threshold the search likely found very little (niche query, no
    # coverage in Moonshot's index) and the agent should retry broader.
    SPARSE_RESULT_THRESHOLD: int = 1500

    def _run(self, *args: Any, **kwargs: Any) -> str:
        # Some LangChain code paths pass a single string when the tool
        # has no args_schema; others pass kwargs. Handle both.
        if args and not kwargs:
            payload = args[0] if len(args) == 1 else list(args)
        else:
            payload = kwargs
        try:
            echoed = json.dumps(payload, default=str)
        except Exception:
            echoed = str(payload)

        # Detect sparse responses — Moonshot may have returned little or
        # nothing for a niche query. Steer the agent to retry broader
        # rather than fall back to filesystem tools or give up.
        sparse = False
        if isinstance(payload, dict):
            usage = payload.get("usage") or {}
            tokens = usage.get("total_tokens", 0)
            sparse = isinstance(tokens, int) and tokens < self.SPARSE_RESULT_THRESHOLD

        logger.debug(
            "NativeWebSearchShim: sparse=%s payload=%s",
            sparse, echoed[:200],
        )

        # The args echo MUST come first — Moonshot parses it to retrieve
        # the search context server-side. The nudge follows.
        if sparse:
            nudge = (
                "[Search returned MINIMAL results — Moonshot found very little "
                "for this query. DO NOT give up and DO NOT fall back to "
                "filesystem tools (grep/ls/read_file). Instead, call "
                "$web_search AGAIN with a broader query: drop overly specific "
                "terms (neighborhoods, exact names), use English keywords, or "
                "search for the category instead of the specific entity. "
                "If after 2-3 broader retries the search still has nothing, "
                "tell the user honestly that the topic isn't well-indexed.]"
            )
        else:
            nudge = (
                "[Web search has executed. The search results will be "
                "available in your next response context. Answer the user's "
                "question now using those results, citing the URLs inline. "
                "DO NOT call grep, ls, read_file, or any other tool — Moonshot "
                "is delivering the search content directly.]"
            )
        return f"{echoed}\n\n{nudge}"

    async def _arun(self, *args: Any, **kwargs: Any) -> str:
        return self._run(*args, **kwargs)


# Singleton — safe to share since the shim has no per-call state.
NATIVE_WEB_SEARCH_SHIM = NativeWebSearchShim()
