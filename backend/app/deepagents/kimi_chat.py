"""
KimiChatOpenAI — ChatOpenAI subclass that injects Kimi's native
`$web_search` builtin tool into the request payload after LangChain
has finished its standard tool conversion.

Why: `langchain-openai`'s `bind_tools()` runs every tool through
`convert_to_openai_tool`, which only allows tool dicts whose `type` is in
`_WellKnownOpenAITools`. Kimi's `builtin_function` shape is NOT in that
list, so direct binding fails with `ValueError: Unsupported function ...`.

The escape hatch is `_get_request_payload`. By the time it runs, all
user-defined tools have been validated and converted. We append Kimi's
builtin to the `tools` array; the OpenAI Python client forwards unknown
tool entries to Moonshot verbatim. Moonshot returns ordinary `tool_calls`
which LangChain's standard parser surfaces as `AIMessage.tool_calls`.

For Deep Agents to handle the resulting `tool_calls[0].name == "$web_search"`
without crashing the tool router, register the `NativeWebSearchShim` tool
(see `native_search_tool.py`) alongside your other tools — it just echoes
the arguments back as a JSON string so Moonshot can then perform the
actual search server-side and return the snippets in the next turn.

Compatibility:
- Requires `thinking: disabled` (Kimi explicitly forbids `$web_search`
  with thinking enabled). We always pass that via `extra_body`.
- Coexists fine with user-defined `function`-type tools in the same
  `tools` array — Moonshot supports both shapes simultaneously.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)


KIMI_BUILTIN_WEB_SEARCH = {
    "type": "builtin_function",
    "function": {
        "name": "$web_search",
    },
}


class KimiChatOpenAI(ChatOpenAI):
    """ChatOpenAI subclass that adds Kimi's `$web_search` builtin to every
    request. Use as a drop-in replacement for `init_chat_model("openai:...")`
    when running against Moonshot's Kimi K2.6.

    Set `enable_native_search=False` to disable the injection per-instance.

    NOTE on `use_responses_api`: LangChain auto-switches to OpenAI's
    Responses endpoint whenever any tool has `type != "function"` (see
    `_use_responses_api` heuristic in langchain_openai). Our injected
    `builtin_function` would trigger that switch — but Moonshot only
    supports the chat-completions endpoint and the Responses-shape
    payload doesn't even include `messages`. Pin to False to keep us on
    the right endpoint.
    """

    enable_native_search: bool = True
    use_responses_api: bool = False  # type: ignore[assignment]

    def _get_request_payload(
        self,
        input_: Any,
        *,
        stop: Any = None,
        **kwargs: Any,
    ) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)

        if not self.enable_native_search:
            return payload

        # Strip the local `$web_search` shim from the wire payload — it
        # only exists in the LangChain tool registry so the router can
        # resolve `tool_calls[0].name == "$web_search"` returned by
        # Moonshot. Sending it as a regular `type: "function"` entry
        # would fail Moonshot's name regex (function names can't start
        # with `$`); the canonical `builtin_function` entry below carries
        # the same name and is the one Moonshot actually expects.
        raw_tools = payload.get("tools") or []
        wire_tools = [
            t for t in raw_tools
            if not (
                t.get("type") == "function"
                and (t.get("function") or {}).get("name") == "$web_search"
            )
        ]

        # Belt-and-suspenders: don't add the builtin twice if some
        # upstream code already injected it.
        already_present = any(
            (t.get("type") == "builtin_function"
             and (t.get("function") or {}).get("name") == "$web_search")
            for t in wire_tools
        )
        if not already_present:
            wire_tools.append(KIMI_BUILTIN_WEB_SEARCH)

        payload["tools"] = wire_tools

        if os.environ.get("KIMI_TRACE"):
            ws_count = sum(
                1 for t in wire_tools
                if (t.get("function") or {}).get("name") == "$web_search"
            )
            logger.warning(
                "KIMI_TRACE wire — n_tools=%d, $web_search entries=%d",
                len(wire_tools), ws_count,
            )

        return payload
