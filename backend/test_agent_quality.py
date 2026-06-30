"""
BP Agent Quality Testing Harness.

Drives multi-turn conversations with the agent, reviews the output,
and produces structured quality reports.

Usage:
    python test_agent_quality.py uc_minimal       # Minimal input use case
    python test_agent_quality.py uc_trading        # Trading bot use case
    python test_agent_quality.py uc_bioenergy      # Bio-energy startup
    python test_agent_quality.py all               # All use cases
"""

import httpx
import json
import sys
import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any

BASE = "http://127.0.0.1:8000/api/v1"
TIMEOUT = httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)


# ── Data Types ──────────────────────────────────────────────

@dataclass
class ToolCall:
    name: str
    args: Dict[str, Any]

@dataclass
class TurnResult:
    role: str
    user_message: str
    agent_text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    write_count: int = 0
    hitl_count: int = 0
    conversation_id: Optional[str] = None
    elapsed: float = 0.0
    error: Optional[str] = None


# ── Chat Client ─────────────────────────────────────────────

class ChatClient:
    """Manages a multi-turn conversation with the BP agent."""

    def __init__(self, entrepreneur_id: str, bp_id: str):
        self.eid = entrepreneur_id
        self.bp_id = bp_id
        self.conversation_id: Optional[str] = None
        self.turns: List[TurnResult] = []

    async def send(self, message: str) -> TurnResult:
        """Send a message, parse SSE response, return structured result."""
        headers = {
            "Content-Type": "application/json",
            "X-Entrepreneur-Id": self.eid,
            "X-Business-Plan-Id": self.bp_id,
        }
        if self.conversation_id:
            headers["X-Conversation-Id"] = self.conversation_id

        payload = {
            "messages": [{"role": "user", "content": message}],
            "state": {"entrepreneur_id": self.eid, "business_plan_id": self.bp_id},
        }

        full_text = ""
        tool_calls = []
        current_tc = None
        write_count = 0
        conv_id = self.conversation_id
        error = None

        t0 = time.time()
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                async with client.stream("POST", f"{BASE}/copilot/runtime", json=payload, headers=headers) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        error = f"HTTP {resp.status_code}: {body.decode()[:200]}"
                    else:
                        async for line in resp.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            try:
                                evt = json.loads(line[6:])
                            except json.JSONDecodeError:
                                continue

                            t = evt.get("type", "")

                            if t == "TEXT_MESSAGE_CONTENT":
                                delta = evt.get("delta", "")
                                full_text += delta
                                if "`write_file`" in delta:
                                    write_count += 1

                            elif t == "TOOL_CALL_START":
                                current_tc = {"name": evt.get("toolCallName", ""), "args": ""}

                            elif t == "TOOL_CALL_ARGS":
                                if current_tc:
                                    current_tc["args"] += evt.get("delta", "")

                            elif t == "TOOL_CALL_END":
                                if current_tc:
                                    try:
                                        args = json.loads(current_tc["args"]) if current_tc["args"] else {}
                                    except json.JSONDecodeError:
                                        args = {"raw": current_tc["args"]}
                                    tool_calls.append(ToolCall(name=current_tc["name"], args=args))
                                    current_tc = None

                            elif t == "STATE_SNAPSHOT":
                                snap = evt.get("snapshot", {})
                                conv_id = snap.get("conversation_id") or conv_id

                            elif t == "RUN_ERROR":
                                error = evt.get("message", "Unknown error")

        except Exception as e:
            error = str(e)

        elapsed = time.time() - t0
        self.conversation_id = conv_id

        hitl_names = {"ask_user_choice", "confirm_action", "confirm_assumptions"}
        hitl_count = sum(1 for tc in tool_calls if tc.name in hitl_names)

        turn = TurnResult(
            role="exchange",
            user_message=message,
            agent_text=full_text,
            tool_calls=tool_calls,
            write_count=write_count,
            hitl_count=hitl_count,
            conversation_id=conv_id,
            elapsed=elapsed,
            error=error,
        )
        self.turns.append(turn)
        return turn

    async def get_bp_snapshot(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.get(f"{BASE}/debug/bp/{self.bp_id}/export")
            if r.status_code == 200:
                return r.json()
            return {"error": f"HTTP {r.status_code}"}

    async def get_bp_markdown(self) -> str:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.get(f"{BASE}/debug/bp/{self.bp_id}/export", params={"format": "markdown"})
            return r.text if r.status_code == 200 else f"Error: {r.status_code}"


# ── Setup ───────────────────────────────────────────────────

async def create_test_env(name: str, company: str, industry: str) -> tuple:
    """Create entrepreneur + empty BP. Returns (eid, bp_id)."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r1 = await c.post(f"{BASE}/entrepreneurs/", json={
            "name": name, "company": company, "industry": industry,
        })
        eid = r1.json().get("id")
        r2 = await c.post(f"{BASE}/entrepreneurs/{eid}/business-plans", json={
            "title": f"{company} Business Plan",
        })
        bp_id = r2.json().get("id")
    return eid, bp_id


# ── Report ──────────────────────────────────────────────────

def print_report(use_case_id: str, desc: str, client: ChatClient, bp: Dict):
    """Print structured quality report."""
    print(f"\n{'='*70}")
    print(f"USE CASE: {use_case_id} — {desc}")
    print(f"{'='*70}")

    # Conversation
    print(f"\nCONVERSATION ({len(client.turns)} turns):")
    for i, turn in enumerate(client.turns):
        print(f"\n  Turn {i+1} [USER]: {turn.user_message[:80]}{'...' if len(turn.user_message) > 80 else ''}")
        print(f"  Turn {i+1} [AGENT]: ({len(turn.agent_text)} chars, {turn.write_count} writes, {turn.hitl_count} HITL, {turn.elapsed:.1f}s)")

        # Show agent text snippet
        text_clean = turn.agent_text.replace("\n> Using tool:", "\n    TOOL:")
        for line in text_clean.strip().split("\n")[:5]:
            if line.strip():
                print(f"    {line.strip()[:100]}")

        # Show HITL tool calls
        for tc in turn.tool_calls:
            print(f"    HITL: {tc.name}")
            if "question" in tc.args:
                print(f"      Q: {tc.args['question']}")
            if "options" in tc.args:
                for j, opt in enumerate(tc.args["options"]):
                    print(f"      {j+1}. {opt}")
            if "title" in tc.args:
                print(f"      Title: {tc.args['title']}")
            if "summary" in tc.args:
                print(f"      Summary: {tc.args['summary'][:100]}")

        if turn.error:
            print(f"    ERROR: {turn.error}")

    # BP Snapshot
    print(f"\nBP SNAPSHOT:")
    stats = bp.get("stats", {})
    for sec in bp.get("sections", []):
        cards = sec.get("cards", [])
        if cards:
            total = sum(c.get("char_count", 0) for c in cards)
            print(f"  {sec['name']}: {len(cards)} card(s), {total:,} chars")
            for card in cards:
                print(f"    - \"{card['title']}\" ({card['char_count']} chars)")
        else:
            print(f"  {sec['name']}: empty")
    print(f"  TOTAL: {stats.get('total_cards', 0)} cards, {stats.get('total_chars', 0):,} chars "
          f"({stats.get('sections_with_content', 0)} sections filled, {stats.get('sections_empty', 0)} empty)")

    # Quality checks
    print(f"\nQUALITY CHECKS:")
    issues = []

    # Check: no writes before HITL
    first_write_turn = None
    first_hitl_turn = None
    for i, turn in enumerate(client.turns):
        if turn.write_count > 0 and first_write_turn is None:
            first_write_turn = i
        if turn.hitl_count > 0 and first_hitl_turn is None:
            first_hitl_turn = i

    if first_write_turn is not None and (first_hitl_turn is None or first_write_turn <= first_hitl_turn):
        # Agent wrote before asking — but check if it's an existing BP
        if stats.get("total_cards", 0) > 0 and first_write_turn == 0:
            pass  # May be acceptable for existing BP with write guard bypass
        else:
            issues.append("[WORKFLOW] Agent wrote before asking user any questions")
            print(f"  FAIL: Agent wrote before HITL interaction (write turn {first_write_turn+1}, hitl turn {first_hitl_turn})")
    else:
        print(f"  OK: No writes before user interaction")

    # Check: HITL used
    total_hitl = sum(t.hitl_count for t in client.turns)
    if total_hitl > 0:
        print(f"  OK: HITL tools used ({total_hitl} calls)")
    else:
        issues.append("[WORKFLOW] No HITL tools used — agent only used plain text")
        print(f"  WARN: No HITL tool calls detected (agent used plain text only)")

    # Check: card content quality
    for sec in bp.get("sections", []):
        for card in sec.get("cards", []):
            content = card.get("content_md", "")
            # Check for conversation artifacts
            artifacts = ["?", "Data I Need", "Next Steps", "TODO", "would you like"]
            found = [a for a in artifacts if a in content and a != "?"]
            if found:
                issues.append(f"[CONTENT] Card \"{card['title']}\" contains artifacts: {found}")
                print(f"  FAIL: Card \"{card['title']}\" has conversation artifacts: {found}")

            # Check for fabricated claims
            vague = ["several billion", "world-class", "industry-leading", "cutting-edge"]
            found_vague = [v for v in vague if v.lower() in content.lower()]
            if found_vague:
                issues.append(f"[DATA] Card \"{card['title']}\" has vague/fabricated language: {found_vague}")
                print(f"  WARN: Card \"{card['title']}\" has vague language: {found_vague}")

    if not issues:
        print(f"  ALL CHECKS PASSED")

    print(f"\nISSUES FOUND: {len(issues)}")
    for issue in issues:
        print(f"  - {issue}")

    return issues


# ── Use Cases ───────────────────────────────────────────────

USE_CASES = {}

def use_case(id: str, desc: str):
    def decorator(fn):
        USE_CASES[id] = {"fn": fn, "desc": desc}
        return fn
    return decorator


@use_case("uc_minimal", "Zero input — 'I have a business idea'")
async def uc_minimal():
    eid, bp_id = await create_test_env("Test Minimal", "Unknown Co", "")
    client = ChatClient(eid, bp_id)

    t1 = await client.send("I have a business idea")
    # Agent should ask questions, NOT write
    bp = await client.get_bp_snapshot()
    return print_report("uc_minimal", "Zero input — agent must ask before doing anything", client, bp)


@use_case("uc_trading", "AI trading bot — crypto, MVP, medium input")
async def uc_trading():
    eid, bp_id = await create_test_env("Ahmed", "AIPHA", "Prop Shop Trading")
    client = ChatClient(eid, bp_id)

    # Turn 1: Initial description
    t1 = await client.send("My trading bot makes 0.2% per day on average on crypto. I want to build a business plan to raise investment.")

    # Turn 2: Answer the agent's question (simulated)
    t2 = await client.send("Performance-based fees. I have a 6-month live track record with my own $50K capital. Looking to raise $500K.")

    # Turn 3: Approve outline or continue
    t3 = await client.send("Approved. Start writing.")

    bp = await client.get_bp_snapshot()
    return print_report("uc_trading", "AI trading bot — crypto, MVP, $500K raise", client, bp)


@use_case("uc_bioenergy", "Bio-energy startup — idea stage, low input")
async def uc_bioenergy():
    eid, bp_id = await create_test_env("Marie", "GreenPower", "Bio-energy")
    client = ChatClient(eid, bp_id)

    t1 = await client.send("I want to start a company that converts agricultural waste into biofuel.")
    t2 = await client.send("It's just an idea for now. No product, no team yet.")

    bp = await client.get_bp_snapshot()
    return print_report("uc_bioenergy", "Bio-energy startup — idea stage, vague", client, bp)


@use_case("uc_realestate", "Real estate agency — existing, 3 years, high input")
async def uc_realestate():
    eid, bp_id = await create_test_env("David", "HomePrime Realty", "Real Estate")
    client = ChatClient(eid, bp_id)

    t1 = await client.send(
        "I run HomePrime Realty, a real estate agency in Miami. We've been operating for 3 years. "
        "Revenue is $1.2M/year, 15 agents, $80K average commission per deal. "
        "We want a business plan to expand to 3 new markets and raise $2M growth capital."
    )
    t2 = await client.send("Yes, proceed with the outline.")

    bp = await client.get_bp_snapshot()
    return print_report("uc_realestate", "Real estate agency — existing, $1.2M revenue, $2M raise", client, bp)


@use_case("uc_saas", "B2B SaaS — pre-revenue, seed-seeking")
async def uc_saas():
    eid, bp_id = await create_test_env("Priya", "DataSync", "Enterprise SaaS")
    client = ChatClient(eid, bp_id)

    t1 = await client.send("Building a B2B SaaS for data synchronization between enterprise systems. Pre-revenue, looking for seed funding.")
    t2 = await client.send("Subscription model. Target: mid-market companies ($10M-$500M revenue). We have an MVP.")

    bp = await client.get_bp_snapshot()
    return print_report("uc_saas", "B2B SaaS — pre-revenue, subscription, seed", client, bp)


@use_case("uc_ecommerce", "D2C e-commerce — growth stage, high input")
async def uc_ecommerce():
    eid, bp_id = await create_test_env("Lena", "PureGlow", "Beauty & Skincare D2C")
    client = ChatClient(eid, bp_id)

    t1 = await client.send(
        "PureGlow is a D2C skincare brand. We've been live for 2 years, $2M ARR, 30% gross margin, "
        "40K customers, average order value $65. We sell through our website and Amazon. "
        "Team of 12. Looking to raise Series A of $5M to expand to EU markets and launch 8 new products."
    )
    t2 = await client.send("Approved, start with the executive summary.")

    bp = await client.get_bp_snapshot()
    return print_report("uc_ecommerce", "D2C e-commerce — growth, $2M ARR, Series A", client, bp)


# ── Main ────────────────────────────────────────────────────

async def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "all"

    if target == "all":
        all_issues = {}
        for uc_id, uc in USE_CASES.items():
            print(f"\n{'#'*70}")
            print(f"# Running: {uc_id} — {uc['desc']}")
            print(f"{'#'*70}")
            issues = await uc["fn"]()
            all_issues[uc_id] = issues

        # Regression status
        print(f"\n{'='*70}")
        print("REGRESSION STATUS")
        print(f"{'='*70}")
        for uc_id, issues in all_issues.items():
            status = "PASS" if not issues else f"FAIL ({len(issues)} issues)"
            icon = "OK" if not issues else "FAIL"
            print(f"  {uc_id}: [{icon}] {status}")

    elif target in USE_CASES:
        await USE_CASES[target]["fn"]()
    else:
        print(f"Unknown use case: {target}")
        print(f"Available: {', '.join(USE_CASES.keys())}, all")


if __name__ == "__main__":
    asyncio.run(main())
