"""
Enhanced copilot testing script — v2.
Tests multi-turn conversations, web search, edge cases, and section updates.
"""

import httpx
import json
import sys
import asyncio
import time

BASE_URL = "http://127.0.0.1:8000/api/v1/copilot/runtime"

ENT_ID = "49af7e01-0cc3-4bf1-bc66-c02ff9919b78"
BP_ID = "8501ab7a-9e6d-4bee-ba24-3bc888b9d94d"


async def send_message(
    message: str,
    conversation_id: str = None,
    extra_messages: list = None,
) -> dict:
    """Send a message to copilot and collect streamed response."""
    messages = extra_messages or []
    messages.append({"role": "user", "content": message})

    payload = {
        "messages": messages,
        "state": {
            "entrepreneur_id": ENT_ID,
            "business_plan_id": BP_ID,
        },
        "properties": {},
    }

    headers = {
        "Content-Type": "application/json",
        "X-Entrepreneur-Id": ENT_ID,
        "X-Business-Plan-Id": BP_ID,
    }
    if conversation_id:
        headers["X-Conversation-Id"] = conversation_id

    full_text = ""
    state_snapshot = {}
    events = []
    tool_calls = []

    timeout = httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)
    t0 = time.time()
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", BASE_URL, json=payload, headers=headers) as resp:
            if resp.status_code != 200:
                body = await resp.aread()
                return {"error": f"HTTP {resp.status_code}: {body.decode()}"}

            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue

                event_type = event.get("type", "")
                events.append(event_type)

                if event_type == "TEXT_MESSAGE_CONTENT":
                    delta = event.get("content", "") or event.get("delta", "")
                    full_text += delta

                elif event_type == "STATE_SNAPSHOT":
                    state_snapshot = event.get("state", {})

                elif event_type == "RUN_ERROR":
                    return {
                        "error": event.get("message", "Unknown error"),
                        "events": events,
                    }

    elapsed = time.time() - t0
    # Deduplicate event list for display
    unique_events = []
    for e in events:
        if not unique_events or unique_events[-1] != e:
            unique_events.append(e)
        elif e == "TEXT_MESSAGE_CONTENT":
            if unique_events[-1] != "TEXT_MESSAGE_CONTENT(...)":
                unique_events[-1] = "TEXT_MESSAGE_CONTENT(...)"

    return {
        "text": full_text,
        "state": state_snapshot,
        "events": unique_events,
        "conversation_id": state_snapshot.get("conversation_id"),
        "elapsed": round(elapsed, 1),
    }


def print_result(label: str, message: str, result: dict):
    """Pretty-print a test result."""
    print(f"\n{'='*60}")
    print(f"TEST: {label}")
    print(f"USER: {message}")
    print(f"{'='*60}")

    if "error" in result:
        print(f"  ERROR: {result['error']}")
        return

    text = result["text"]
    elapsed = result.get("elapsed", "?")
    events = result.get("events", [])

    display_text = text if len(text) < 2000 else text[:2000] + "...[truncated]"
    print(f"\n  ASSISTANT ({len(text)} chars, {elapsed}s):\n{display_text}")
    print(f"\n  EVENTS: {events}")
    conv_id = result.get("conversation_id")
    if conv_id:
        print(f"  CONVERSATION ID: {conv_id}")


# ── Test Suites ──────────────────────────────────────────────────

async def test_multiturn():
    """Test multi-turn conversation with context retention."""
    print("\n" + "#"*60)
    print("# MULTI-TURN CONVERSATION TEST")
    print("#"*60)

    # Turn 1: Introduction
    msg1 = "Hello! I'm Sarah, founder of CloudKitchen Pro. We're building a ghost kitchen management platform for restaurant chains."
    r1 = await send_message(msg1)
    print_result("Turn 1: Introduction", msg1, r1)
    conv_id = r1.get("conversation_id")

    # Turn 2: More context — should reference "CloudKitchen Pro" and "ghost kitchen"
    msg2 = "Our platform helps restaurants launch delivery-only kitchens with 70% less capital. We already have 12 paying customers and $40K MRR."
    r2 = await send_message(msg2, conversation_id=conv_id)
    print_result("Turn 2: Business details", msg2, r2)

    # Turn 3: Ask for specific section — should use info from turns 1+2
    msg3 = "Write the executive summary section for my business plan."
    r3 = await send_message(msg3, conversation_id=conv_id)
    print_result("Turn 3: Exec summary request", msg3, r3)

    # Verification: exec summary should mention CloudKitchen Pro, ghost kitchen, 12 customers, $40K MRR
    text = r3.get("text", "").lower()
    checks = {
        "company name": "cloudkitchen" in text,
        "ghost kitchen": "ghost kitchen" in text or "delivery" in text,
        "12 customers": "12" in text,
        "$40K MRR": "40" in text or "mrr" in text,
    }
    print("\n  CONTEXT RETENTION CHECKS:")
    all_pass = True
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_pass = False
        print(f"    [{status}] {check}")

    # Turn 4: Correction — test that updates work
    msg4 = "Actually, we now have 18 customers and $55K MRR. Please update the executive summary."
    r4 = await send_message(msg4, conversation_id=conv_id)
    print_result("Turn 4: Correction/update", msg4, r4)

    text4 = r4.get("text", "").lower()
    checks4 = {
        "updated customer count (18)": "18" in text4,
        "updated MRR ($55K)": "55" in text4,
    }
    print("\n  UPDATE CHECKS:")
    for check, passed in checks4.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_pass = False
        print(f"    [{status}] {check}")

    return all_pass


async def test_web_search():
    """Test that $web_search enriches responses with real-time data."""
    print("\n" + "#"*60)
    print("# WEB SEARCH ENRICHMENT TEST")
    print("#"*60)

    # Ask something that requires current data
    msg = "What is the current size of the global ghost kitchen market? Include recent statistics and growth projections."
    r = await send_message(msg)
    print_result("Web search: Market data", msg, r)

    text = r.get("text", "").lower()
    # Web search should produce responses with actual numbers, years, and data
    checks = {
        "contains market size ($)": "$" in text or "billion" in text or "million" in text,
        "contains growth data": "cagr" in text or "growth" in text or "%" in text,
        "contains year references": "2024" in text or "2025" in text or "2026" in text or "2030" in text,
    }
    print("\n  WEB SEARCH DATA CHECKS:")
    all_pass = True
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_pass = False
        print(f"    [{status}] {check}")

    return all_pass


async def test_section_generation():
    """Test generating individual BP sections."""
    print("\n" + "#"*60)
    print("# SECTION GENERATION TEST")
    print("#"*60)

    # First provide business context
    msg1 = "I'm building CloudKitchen Pro, a SaaS platform for ghost kitchen management. We help restaurant chains launch delivery-only kitchens. We have 18 customers, $55K MRR, and want to raise $3M Series A."
    r1 = await send_message(msg1)
    print_result("Context setup", msg1, r1)
    conv_id = r1.get("conversation_id")

    sections = [
        ("Team section", "Write the team section. Our team includes: Sarah Chen (CEO, ex-DoorDash), Mike Park (CTO, ex-AWS), and Lisa Wang (COO, ex-CloudKitchens). We're hiring a VP Sales."),
        ("Business model", "Write the business model section. We charge $500/month per kitchen location plus 2% of GMV processed through our platform."),
        ("Funding request", "Write the funding request section. We're raising $3M Series A to expand to 10 new cities, hire 15 engineers, and launch our analytics module."),
    ]

    all_pass = True
    for label, msg in sections:
        r = await send_message(msg, conversation_id=conv_id)
        print_result(label, msg, r)
        text = r.get("text", "")
        if len(text) < 200:
            print(f"    [FAIL] Response too short ({len(text)} chars)")
            all_pass = False
        else:
            print(f"    [PASS] Response length OK ({len(text)} chars)")

    return all_pass


async def test_edge_cases():
    """Test edge cases and error handling."""
    print("\n" + "#"*60)
    print("# EDGE CASE TEST")
    print("#"*60)

    all_pass = True

    # Test 1: Very short message
    msg1 = "Hi"
    r1 = await send_message(msg1)
    print_result("Edge: Short message", msg1, r1)
    if r1.get("text"):
        print("    [PASS] Got response for short message")
    else:
        print("    [FAIL] No response for short message")
        all_pass = False

    # Test 2: Question about the plan (not generation)
    msg2 = "Can you help me understand what sections a business plan should have?"
    r2 = await send_message(msg2)
    print_result("Edge: Question (not generation)", msg2, r2)
    text2 = r2.get("text", "").lower()
    # Should NOT trigger orchestrator - should be a conversational response
    events2 = r2.get("events", [])
    if "Starting business plan generation" in r2.get("text", ""):
        print("    [FAIL] Question triggered orchestrator generation!")
        all_pass = False
    else:
        print("    [PASS] Question handled as conversation")

    # Test 3: Ambiguous command (should NOT trigger generation)
    msg3 = "How can I create a better business plan?"
    r3 = await send_message(msg3)
    print_result("Edge: Ambiguous (should not generate)", msg3, r3)
    if "Starting business plan generation" in r3.get("text", ""):
        print("    [FAIL] Ambiguous message triggered orchestrator!")
        all_pass = False
    else:
        print("    [PASS] Ambiguous message handled as conversation")

    # Test 4: Non-English content handling
    msg4 = "Can you write a market analysis for a fintech startup targeting the French market? Include data about the marché français."
    r4 = await send_message(msg4)
    print_result("Edge: Non-English content", msg4, r4)
    if r4.get("text") and len(r4["text"]) > 100:
        print("    [PASS] Handled non-English content")
    else:
        print("    [FAIL] Poor non-English handling")
        all_pass = False

    # Test 5: Request for something outside BP scope
    msg5 = "What's the weather like today?"
    r5 = await send_message(msg5)
    print_result("Edge: Off-topic", msg5, r5)
    if r5.get("text"):
        print("    [PASS] Handled off-topic gracefully")
    else:
        print("    [FAIL] Failed on off-topic message")
        all_pass = False

    return all_pass


async def test_full_generation():
    """Test full BP generation via orchestrator."""
    print("\n" + "#"*60)
    print("# FULL GENERATION TEST")
    print("#"*60)

    msg = "Generate my business plan"
    r = await send_message(msg)
    print_result("Full generation", msg, r)

    text = r.get("text", "")
    # Should mention completed steps
    checks = {
        "mentions generation started": "generat" in text.lower(),
        "mentions completion": "complete" in text.lower() or "saved" in text.lower() or "steps" in text.lower(),
    }
    all_pass = True
    print("\n  GENERATION CHECKS:")
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_pass = False
        print(f"    [{status}] {check}")

    return all_pass


async def verify_neo4j_state():
    """Verify the final state in Neo4j."""
    print("\n" + "#"*60)
    print("# NEO4J VERIFICATION")
    print("#"*60)

    from app.core.neo4j_db import neo4j_conn
    await neo4j_conn.connect()

    result = await neo4j_conn.execute_query(
        'MATCH (bp:BusinessPlan {id: $bp_id})-[:HAS_TAB]->(t:Tab)-[:HAS_CARD]->(c:Card) '
        'RETURN t.name as tab, c.title as card, size(c.content_md) as chars '
        'ORDER BY t.order_index, c.order_index',
        {"bp_id": BP_ID}
    )

    print(f"\n  BP has {len(result)} cards:")
    total_chars = 0
    for r in result:
        chars = r["chars"] or 0
        total_chars += chars
        print(f"    {r['tab']:30s} | {r['card']:40s} | {chars:>5d} chars")
    print(f"\n  Total content: {total_chars:,} chars ({total_chars/1000:.1f}K)")

    await neo4j_conn.close()
    return len(result) > 0


# ── Main ─────────────────────────────────────────────────────────

async def main():
    test_name = sys.argv[1] if len(sys.argv) > 1 else "all"
    results = {}

    if test_name in ("multiturn", "all"):
        results["multiturn"] = await test_multiturn()

    if test_name in ("websearch", "all"):
        results["websearch"] = await test_web_search()

    if test_name in ("sections", "all"):
        results["sections"] = await test_section_generation()

    if test_name in ("edge", "all"):
        results["edge"] = await test_edge_cases()

    if test_name in ("generate", "all"):
        results["generate"] = await test_full_generation()

    if test_name in ("verify", "all"):
        results["verify"] = await verify_neo4j_state()

    print("\n" + "="*60)
    print("RESULTS SUMMARY")
    print("="*60)
    for name, passed in results.items():
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] {name}")


if __name__ == "__main__":
    asyncio.run(main())
