"""
Interactive copilot testing script.
Sends messages to the CopilotKit runtime and parses SSE responses.
"""

import httpx
import json
import sys
import asyncio

BASE_URL = "http://127.0.0.1:8000/api/v1/copilot/runtime"

ENT_ID = "49af7e01-0cc3-4bf1-bc66-c02ff9919b78"
BP_ID = "8501ab7a-9e6d-4bee-ba24-3bc888b9d94d"


async def send_message(message: str, conversation_id: str = None) -> dict:
    """Send a message to copilot and collect streamed response."""
    payload = {
        "messages": [
            {"role": "user", "content": message}
        ],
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

    timeout = httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)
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
                    delta = event.get("delta", "")
                    full_text += delta

                elif event_type == "STATE_SNAPSHOT":
                    state_snapshot = event.get("state", {})

                elif event_type == "RUN_ERROR":
                    return {
                        "error": event.get("message", "Unknown error"),
                        "events": events,
                    }

    return {
        "text": full_text,
        "state": state_snapshot,
        "events": events,
        "conversation_id": state_snapshot.get("conversation_id"),
    }


async def run_test(label: str, message: str, conversation_id: str = None):
    """Run a single test and print results."""
    print(f"\n{'='*60}")
    print(f"TEST: {label}")
    print(f"USER: {message}")
    print(f"{'='*60}")

    result = await send_message(message, conversation_id)

    if "error" in result:
        print(f"ERROR: {result['error']}")
        return result

    text = result["text"]
    events = result["events"]
    conv_id = result.get("conversation_id")

    # Truncate long responses for display
    display_text = text if len(text) < 2000 else text[:2000] + "...[truncated]"
    print(f"\nASSISTANT ({len(text)} chars):\n{display_text}")
    print(f"\nEVENTS: {events}")
    if conv_id:
        print(f"CONVERSATION ID: {conv_id}")

    return result


async def main():
    test_name = sys.argv[1] if len(sys.argv) > 1 else "all"

    if test_name in ("1", "greeting", "all"):
        r = await run_test(
            "1. Greeting / Introduction",
            "Hello! I'm building a clean energy SaaS platform called GreenTech Solutions. Can you help me create a business plan?"
        )
        conv_id = r.get("conversation_id")

    if test_name in ("2", "questions", "all"):
        r = await run_test(
            "2. Agent Asking Questions",
            "We're building a platform that helps commercial buildings monitor and optimize their energy consumption using IoT sensors and AI. We want to raise $2M seed funding.",
        )

    if test_name in ("3", "market", "all"):
        r = await run_test(
            "3. Market Analysis Generation",
            "Please write the market analysis section for my business plan. Focus on the smart building and energy management market.",
        )

    if test_name in ("4", "exec_summary", "all"):
        r = await run_test(
            "4. Executive Summary Generation",
            "Now write the executive summary section based on what you know about my business.",
        )

    if test_name in ("5", "update", "all"):
        r = await run_test(
            "5. Update Section",
            "Update the market analysis to include the European market potential and mention that the EU Green Deal is driving demand.",
        )

    if test_name in ("6", "generate_bp", "all"):
        r = await run_test(
            "6. Full BP Generation",
            "Generate my business plan",
        )

    print("\n" + "="*60)
    print("TESTS COMPLETE")
    print("="*60)


if __name__ == "__main__":
    asyncio.run(main())
