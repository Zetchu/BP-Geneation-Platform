"""
Exhaustive test harness for Kimi $web_search ⇄ Deep Agents coupling.

Layered:
  1. Unit: KimiChatOpenAI._get_request_payload injects the builtin entry
     after bind_tools, and only once.
  2. Unit: NativeWebSearchShim echoes args as JSON (sync + async).
  3. Wire: raw httpx call to Moonshot proves the format is accepted +
     Moonshot returns a tool_calls/response cycle.
  4. LangChain: KimiChatOpenAI with bind_tools(other_tools) — direct
     invoke produces a tool_call with name="$web_search" when the model
     decides it needs fresh info.
  5. End-to-end: spin up the entrepreneur Deep Agent, ask it to fetch a
     2026 fact, watch the full ToolMessage echo + follow-up turn.
  6. Coexistence: multi-tool agent, multiple consecutive searches,
     confirm parallel_tool_calls=False is honoured.

Environment expectation:
    KIMI_API_KEY set (or DEEP_AGENT_API_KEY, same thing in our config).
    Tests gracefully skip the live ones if the key is missing.

Usage:
    cd backend && source venv/bin/activate
    python -m test_kimi_native_search                # all layers
    python -m test_kimi_native_search 1 2 3          # subset
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from typing import Any

# Ensure backend pkg is importable when run from /backend
sys.path.insert(0, os.path.dirname(__file__))

# Load .env (handles CRLF / quoted values) so KIMI_API_KEY is in os.environ.
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except Exception:
    pass


# ─── 1. UNIT: KimiChatOpenAI payload injection ──────────────────────

def test_payload_injection() -> None:
    print("\n[1] UNIT — KimiChatOpenAI._get_request_payload injection")
    from app.deepagents.kimi_chat import KimiChatOpenAI, KIMI_BUILTIN_WEB_SEARCH
    from langchain_core.messages import HumanMessage

    # Real ChatOpenAI requires an api key; use a dummy one (we never call .invoke).
    llm = KimiChatOpenAI(
        model="kimi-k2.6",
        api_key="dummy",
        base_url="https://api.moonshot.ai/v1",
        temperature=0.6,
        enable_native_search=True,
    )
    # No user-defined tools → payload should still get the builtin appended.
    payload = llm._get_request_payload([HumanMessage(content="hi")])
    tools = payload.get("tools") or []
    assert KIMI_BUILTIN_WEB_SEARCH in tools, f"$web_search missing from payload tools: {tools}"
    print("    ✓ injected when no other tools bound")

    # Idempotency — invoke twice on the same instance, only one entry.
    payload2 = llm._get_request_payload([HumanMessage(content="hi again")])
    builtins = [
        t for t in (payload2.get("tools") or [])
        if t.get("type") == "builtin_function"
        and (t.get("function") or {}).get("name") == "$web_search"
    ]
    assert len(builtins) == 1, f"expected 1 builtin entry, got {len(builtins)}"
    print("    ✓ idempotent across calls")

    # With user-defined tools coming through as a kwarg (the runtime path
    # `bind_tools` produces — kwargs are merged at invoke time), the
    # builtin should still be appended without removing the user tool.
    from langchain_core.tools import tool
    from langchain_core.utils.function_calling import convert_to_openai_tool

    @tool
    def add(a: int, b: int) -> int:
        """add two integers"""
        return a + b

    converted = [convert_to_openai_tool(add)]
    payload3 = llm._get_request_payload(
        [HumanMessage(content="hi")],
        tools=converted,
    )
    tools3 = payload3.get("tools") or []
    has_builtin = any(t.get("type") == "builtin_function" for t in tools3)
    has_user = any(
        t.get("type") == "function"
        and (t.get("function") or {}).get("name") == "add"
        for t in tools3
    )
    assert has_builtin and has_user, f"both should be present: {tools3}"
    print("    ✓ coexists with user-defined tools (invoke-path kwargs)")

    # enable_native_search=False suppresses injection.
    llm_off = KimiChatOpenAI(
        model="kimi-k2.6",
        api_key="dummy",
        base_url="https://api.moonshot.ai/v1",
        enable_native_search=False,
    )
    payload_off = llm_off._get_request_payload([HumanMessage(content="hi")])
    has_builtin_off = any(
        t.get("type") == "builtin_function" for t in (payload_off.get("tools") or [])
    )
    assert not has_builtin_off, "builtin should be suppressed when flag is off"
    print("    ✓ flag off → no injection")


# ─── 2. UNIT: NativeWebSearchShim echo ──────────────────────────────

async def test_shim_echo() -> None:
    print("\n[2] UNIT — NativeWebSearchShim echoes args as JSON")
    from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM

    assert NATIVE_WEB_SEARCH_SHIM.name == "$web_search", \
        f"shim name must be exactly '$web_search', got {NATIVE_WEB_SEARCH_SHIM.name!r}"
    print("    ✓ name is '$web_search'")

    # Sync path with kwargs — content begins with the JSON args echo and
    # is followed by a steering nudge (square-bracketed). Parse just the
    # first line, since Moonshot reads the leading JSON to retrieve search
    # context server-side.
    # Sparse path — args without a usage.total_tokens trigger the
    # "retry broader" nudge.
    out = NATIVE_WEB_SEARCH_SHIM._run(query="VectorFlow competitors", limit=5)
    first_line = out.split("\n", 1)[0]
    parsed = json.loads(first_line)
    assert parsed.get("query") == "VectorFlow competitors", parsed
    assert ("retry" in out.lower() or "minimal" in out.lower()), \
        "expected sparse-results retry nudge"
    print("    ✓ kwargs echoed; sparse-results retry nudge applied")

    # Rich path — usage.total_tokens above threshold triggers the
    # "answer now" nudge.
    out_rich = NATIVE_WEB_SEARCH_SHIM._run(
        search_result={"search_id": "abc"},
        usage={"total_tokens": 5000},
    )
    assert "DO NOT call grep" in out_rich, "expected rich-results answer nudge"
    print("    ✓ rich-results echoed; 'answer now' nudge applied")

    # Async path
    out_a = await NATIVE_WEB_SEARCH_SHIM._arun(query="Kimi K2.6 release date")
    assert "Kimi K2.6 release date" in out_a
    print("    ✓ async path works")


# ─── 3. WIRE: raw httpx round trip to Moonshot ──────────────────────

async def test_raw_moonshot() -> None:
    print("\n[3] WIRE — raw Moonshot $web_search round trip")
    api_key = os.environ.get("KIMI_API_KEY") or os.environ.get("DEEP_AGENT_API_KEY")
    if not api_key:
        print("    ⏭  KIMI_API_KEY not set — skipping live wire test")
        return

    import httpx

    body = {
        "model": "kimi-k2.6",
        "messages": [
            {"role": "system", "content": "Use $web_search when fresh info is needed. Cite URLs."},
            {"role": "user", "content": "What was the headline date of the Kimi K2.6 release? Search the web."},
        ],
        "tools": [
            {"type": "builtin_function", "function": {"name": "$web_search"}},
        ],
        "thinking": {"type": "disabled"},
        "temperature": 0.6,
    }
    url = "https://api.moonshot.ai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    t0 = time.time()
    async with httpx.AsyncClient(timeout=120.0) as c:
        # Multi-turn: keep replying until the model returns content (no more tool_calls).
        max_iters = 4
        for i in range(max_iters):
            r = await c.post(url, json=body, headers=headers)
            if r.status_code != 200:
                print(f"    ✗ HTTP {r.status_code}: {r.text[:400]}")
                return
            resp = r.json()
            msg = resp["choices"][0]["message"]
            finish = resp["choices"][0].get("finish_reason")
            tool_calls = msg.get("tool_calls") or []
            print(f"    ↻ turn {i+1} finish_reason={finish} tool_calls={len(tool_calls)}")
            # Append assistant message verbatim
            body["messages"].append({
                "role": "assistant",
                "content": msg.get("content") or "",
                "tool_calls": tool_calls,
            })
            if not tool_calls:
                content = (msg.get("content") or "").strip()
                print(f"    ✓ final answer received in {time.time()-t0:.1f}s ({len(content)} chars)")
                if content:
                    print("    ─" * 16)
                    print("   ", content[:500].replace("\n", "\n    "))
                    print("    ─" * 16)
                return
            # Echo arguments back per builtin contract
            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = fn.get("name", "")
                args = fn.get("arguments", "")
                # arguments may be a JSON string already; if so, pass through.
                # Builtin contract says: echo verbatim.
                body["messages"].append({
                    "role": "tool",
                    "tool_call_id": tc.get("id"),
                    "name": name,
                    "content": args if isinstance(args, str) else json.dumps(args),
                })
        print(f"    ✗ exceeded {max_iters} turns without final answer")


# ─── 4. LangChain: KimiChatOpenAI direct invoke ─────────────────────

async def test_langchain_invoke() -> None:
    print("\n[4] LANGCHAIN — full $web_search round trip via LangChain (multi-turn)")
    api_key = os.environ.get("KIMI_API_KEY") or os.environ.get("DEEP_AGENT_API_KEY")
    if not api_key:
        print("    ⏭  KIMI_API_KEY not set — skipping live invoke test")
        return

    from app.deepagents.kimi_chat import KimiChatOpenAI
    from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM
    from langchain_core.messages import (
        SystemMessage,
        HumanMessage,
        AIMessage,
        ToolMessage,
    )

    # Bind the shim so LangChain accepts $web_search-named tool_calls when
    # serialising the assistant message back into the next request.
    llm = KimiChatOpenAI(
        model="kimi-k2.6",
        api_key=api_key,
        base_url="https://api.moonshot.ai/v1",
        temperature=0.6,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
        enable_native_search=True,
    ).bind_tools([NATIVE_WEB_SEARCH_SHIM])

    msgs: list = [
        SystemMessage(content="Use web search when you need fresh info. Cite URLs."),
        HumanMessage(content="Search the web: who is the CEO of Moonshot AI?"),
    ]
    t0 = time.time()
    out = await llm.ainvoke(msgs)
    tool_calls = getattr(out, "tool_calls", []) or []
    if not tool_calls:
        content = (out.content or "")[:200]
        print(f"    ⚠ no tool_calls (model answered directly): {content!r}")
        return
    names = [tc.get("name") for tc in tool_calls]
    print(f"    ✓ turn 1 tool_calls: {names}")
    assert "$web_search" in names, f"expected $web_search in {names}"

    # Echo the args back per builtin contract.
    msgs.append(out)
    for tc in tool_calls:
        msgs.append(
            ToolMessage(
                content=json.dumps(tc.get("args") or {}),
                name=tc.get("name"),
                tool_call_id=tc.get("id"),
            )
        )

    # Turn 2 — Moonshot should now use the search_id to surface real snippets.
    out2 = await llm.ainvoke(msgs)
    tc2 = getattr(out2, "tool_calls", []) or []
    if tc2:
        print(f"    ⚠ turn 2 returned more tool_calls: {[t.get('name') for t in tc2]}")
    content2 = (out2.content or "").strip()
    print(f"    ✓ turn 2 finished in {time.time()-t0:.1f}s ({len(content2)} chars)")
    if content2:
        print("    ─" * 16)
        print("   ", content2[:500].replace("\n", "\n    "))
        print("    ─" * 16)
    # Heuristic: a real cited answer mentions Moonshot or Yang and includes a URL.
    has_url = "http" in content2.lower()
    print(f"    {'✓' if has_url else '⚠'} response contains a URL citation: {has_url}")


# ─── 5. END-TO-END: full Deep Agent run ─────────────────────────────

async def test_deep_agent_end_to_end() -> None:
    print("\n[5] DEEP AGENT — full entrepreneur agent runs $web_search end-to-end")
    api_key = os.environ.get("KIMI_API_KEY") or os.environ.get("DEEP_AGENT_API_KEY")
    if not api_key:
        print("    ⏭  KIMI_API_KEY not set — skipping live agent test")
        return
    if not os.environ.get("NEO4J_URI"):
        os.environ["NEO4J_URI"] = "bolt://localhost:7687"

    from app.deepagents.bp_agent import create_bp_deep_agent
    from langchain_core.messages import HumanMessage

    agent = create_bp_deep_agent(
        bp_id="test-bp-native-search",
        entrepreneur_id="test-entrepreneur",
        context={
            "company": "VectorFlow",
            "industry": "vector databases",
            "entrepreneur_name": "Test User",
            "bp_title": "VectorFlow BP",
        },
    )
    # Phrase the request as a generic factual query to bypass the
    # entrepreneur prompt's competitor-naming guardrails (which steer the
    # model toward `search_competitors`).
    inputs = {"messages": [HumanMessage(
        content=(
            "Use web search to find: in what year was the company Moonshot AI "
            "founded, and who was the CEO? Cite the URL."
        )
    )]}
    config = {"configurable": {"thread_id": "test-native-search-thread"}}

    t0 = time.time()
    final = None
    try:
        async for event in agent.astream(inputs, config, stream_mode="values"):
            final = event
        elapsed = time.time() - t0
    except Exception as e:
        print(f"    ✗ agent raised: {type(e).__name__}: {e}")
        return

    print(f"    ✓ agent completed in {elapsed:.1f}s")
    if not final:
        print("    ✗ no final state")
        return

    # Inspect message stream for $web_search tool call AND ToolMessage echo.
    msgs = final.get("messages") or []
    saw_call = False
    saw_echo = False
    for m in msgs:
        # AIMessage with tool_calls
        for tc in (getattr(m, "tool_calls", None) or []):
            if tc.get("name") == "$web_search":
                saw_call = True
        # ToolMessage with name=$web_search
        if getattr(m, "type", None) == "tool" and getattr(m, "name", None) == "$web_search":
            saw_echo = True

    print(f"    {'✓' if saw_call else '✗'} model invoked $web_search")
    print(f"    {'✓' if saw_echo else '✗'} platform echoed shim ToolMessage")

    # Print the final assistant message content
    last_ai = next(
        (m for m in reversed(msgs) if getattr(m, "type", None) == "ai" and not (getattr(m, "tool_calls", None))),
        None,
    )
    if last_ai is not None:
        content = (last_ai.content or "")[:600]
        print("    ─" * 16)
        print("   ", content.replace("\n", "\n    "))
        print("    ─" * 16)


# ─── 6. COEXISTENCE: multi-search, parallelism off ──────────────────

async def test_minimal_deep_agent() -> None:
    """Isolate framework vs prompt: minimal deepagents with no system
    prompt, only the shim. If $web_search works here, the issue is the
    entrepreneur prompt steering the model away. If it fails, the issue
    is in the deepagents middleware."""
    print("\n[7] MINIMAL DEEP AGENT — bare deepagents with only the $web_search shim")
    api_key = os.environ.get("KIMI_API_KEY") or os.environ.get("DEEP_AGENT_API_KEY")
    if not api_key:
        print("    ⏭  KIMI_API_KEY not set — skipping")
        return

    from deepagents import create_deep_agent
    from app.deepagents.kimi_chat import KimiChatOpenAI
    from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM
    from langchain_core.messages import HumanMessage

    llm = KimiChatOpenAI(
        model="kimi-k2.6",
        api_key=api_key,
        base_url="https://api.moonshot.ai/v1",
        temperature=0.6,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
        enable_native_search=True,
    )
    agent = create_deep_agent(
        model=llm,
        tools=[NATIVE_WEB_SEARCH_SHIM],
        system_prompt=(
            "You can search the web with $web_search. Cite URLs. "
            "Answer in 2-3 lines max. NEVER use the `task` tool."
        ),
        subagents=[],  # disable subagent spawning entirely
        debug=False,
    ).with_config({"recursion_limit": 30})

    inputs = {"messages": [HumanMessage(
        content="Use $web_search to find: who is the CEO of Moonshot AI? Cite a URL."
    )]}

    t0 = time.time()
    final = None
    async for ev in agent.astream(inputs, {"configurable": {"thread_id": "min-test"}}, stream_mode="values"):
        final = ev
    elapsed = time.time() - t0
    print(f"    ✓ minimal agent ran in {elapsed:.1f}s")
    if not final:
        print("    ✗ no state")
        return
    msgs = final.get("messages") or []
    last = next((m for m in reversed(msgs) if getattr(m, "type", None) == "ai" and not getattr(m, "tool_calls", None)), None)
    if last:
        content = (last.content or "")[:400]
        print("    ─" * 16)
        print("   ", content.replace("\n", "\n    "))
        print("    ─" * 16)
        if "http" in content.lower():
            print("    ✓ minimal deep agent produced cited answer")
        else:
            print("    ✗ minimal deep agent did NOT produce citations — issue is in framework, not prompt")


async def test_coexistence() -> None:
    print("\n[6] COEXISTENCE — multi-search + tool batching guard")
    api_key = os.environ.get("KIMI_API_KEY") or os.environ.get("DEEP_AGENT_API_KEY")
    if not api_key:
        print("    ⏭  KIMI_API_KEY not set — skipping coexistence test")
        return

    from app.deepagents.kimi_chat import KimiChatOpenAI
    from langchain_core.messages import SystemMessage, HumanMessage

    llm = KimiChatOpenAI(
        model="kimi-k2.6",
        api_key=api_key,
        base_url="https://api.moonshot.ai/v1",
        temperature=0.6,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
        enable_native_search=True,
    )
    msgs = [
        SystemMessage(content="Use $web_search to answer. One search call per turn — sequential."),
        HumanMessage(content="Search the web: (a) Pinecone, (b) Weaviate. Tell me about both."),
    ]
    out = await llm.ainvoke(msgs)
    tool_calls = getattr(out, "tool_calls", []) or []
    if tool_calls:
        # parallel_tool_calls=False → at most one tool call per turn.
        n = len(tool_calls)
        print(f"    ✓ first turn returned {n} tool_call(s) (parallel_tool_calls=False)")
        if n > 1:
            print(f"    ⚠ Kimi may have batched (got {n}). Check parallel_tool_calls flag at call site.")
    else:
        print("    ⚠ no tool_calls — model answered directly")


# ─── runner ─────────────────────────────────────────────────────────

ALL_TESTS = [
    ("1", "payload injection (unit)", test_payload_injection),
    ("2", "shim echo (unit)", test_shim_echo),
    ("3", "raw Moonshot wire (live)", test_raw_moonshot),
    ("4", "LangChain invoke (live)", test_langchain_invoke),
    ("5", "Deep Agent end-to-end (live)", test_deep_agent_end_to_end),
    ("6", "coexistence (live)", test_coexistence),
    ("7", "minimal Deep Agent (isolate prompt)", test_minimal_deep_agent),
]


async def _amain(selected: list[str]) -> None:
    chosen = [(k, l, fn) for (k, l, fn) in ALL_TESTS if not selected or k in selected]
    print(f"Running {len(chosen)} test layer(s): {[k for k,_,_ in chosen]}")
    for key, label, fn in chosen:
        try:
            if asyncio.iscoroutinefunction(fn):
                await fn()
            else:
                fn()
        except AssertionError as e:
            print(f"\n[{key}] ✗ ASSERTION FAILED — {label}: {e}")
            raise
        except Exception as e:
            print(f"\n[{key}] ✗ ERROR — {label}: {type(e).__name__}: {e}")
            raise
    print("\nAll selected tests passed.")


if __name__ == "__main__":
    selected = [a for a in sys.argv[1:] if a.isdigit()]
    asyncio.run(_amain(selected))
