"""
Agent Chat Harness — mimics the CopilotKit chat widget accurately.

What this does that test_agent_quality.py doesn't:
- Parses TOOL_CALL_START/ARGS/END events to reconstruct HITL tool calls exactly
- Detects HITL pauses and resumes with role="tool" messages carrying the matching
  tool_call_id (the exact payload shape the widget sends back via respond())
- Mimics the exact response strings the widget UI produces:
    * ask_user_choice       → the literal option text (or a custom string)
    * confirm_action        → "approved" | "modify: ..." | "rejected"
    * confirm_assumptions   → "approved" | "approved with changes: ..." | "rejected — please ask me for the correct values"
- Supports scripted user policies that drive long multi-turn BP development flows
- Emits a structured report per use case: per-turn metrics + final BP snapshot + quality checks

Usage:
    python test_agent_chat.py uc_trading_deep
    python test_agent_chat.py uc_saas_deep
    python test_agent_chat.py uc_realestate_deep
    python test_agent_chat.py all
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import httpx


import os
BASE = os.environ.get("BP_STUDIO_BASE", "http://127.0.0.1:8000/api/v1")
TIMEOUT = httpx.Timeout(connect=30.0, read=600.0, write=30.0, pool=30.0)
EXPORT_POLL_INTERVAL = 10  # seconds between job-status polls during investor-pack test
EXPORT_MAX_WAIT = 1800  # 30 min upper bound

HITL_TOOLS = {"ask_user_choice", "confirm_action", "confirm_assumptions"}


# ── Data ──────────────────────────────────────────────────────────────

@dataclass
class ToolCall:
    id: str
    name: str
    args: Dict[str, Any]


@dataclass
class TurnResult:
    role: str                       # "user" or "tool"
    sent: str
    agent_text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    elapsed: float = 0.0
    error: Optional[str] = None
    # populated from SSE
    status_lines: List[str] = field(default_factory=list)

    @property
    def pending_hitl(self) -> Optional[ToolCall]:
        for tc in self.tool_calls:
            if tc.name in HITL_TOOLS:
                return tc
        return None


# ── Chat Client ───────────────────────────────────────────────────────

class ChatClient:
    """Accurate mimic of the CopilotKit chat widget."""

    def __init__(self, entrepreneur_id: str, bp_id: str):
        self.eid = entrepreneur_id
        self.bp_id = bp_id
        self.conversation_id: Optional[str] = None
        self.turns: List[TurnResult] = []

    def _headers(self) -> Dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "X-Entrepreneur-Id": self.eid,
            "X-Business-Plan-Id": self.bp_id,
        }
        if self.conversation_id:
            h["X-Conversation-Id"] = self.conversation_id
        return h

    async def _send(self, messages: List[Dict[str, Any]], sent_preview: str, role: str) -> TurnResult:
        payload = {
            "messages": messages,
            "state": {"entrepreneur_id": self.eid, "business_plan_id": self.bp_id},
        }

        full_text: List[str] = []
        status_lines: List[str] = []
        tool_calls: List[ToolCall] = []
        current: Optional[Dict[str, Any]] = None
        conv_id = self.conversation_id
        error: Optional[str] = None

        t0 = time.time()
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                async with client.stream(
                    "POST", f"{BASE}/copilot/runtime", json=payload, headers=self._headers()
                ) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        error = f"HTTP {resp.status_code}: {body.decode()[:200]}"
                    else:
                        async for line in resp.aiter_lines():
                            if line.startswith(": "):
                                # SSE keepalive — ignore
                                continue
                            if not line.startswith("data: "):
                                continue
                            try:
                                evt = json.loads(line[6:])
                            except json.JSONDecodeError:
                                continue

                            t = evt.get("type", "")
                            if t == "TEXT_MESSAGE_CONTENT":
                                delta = evt.get("delta", "") or ""
                                full_text.append(delta)
                                # Capture status lines emitted by streaming.py ("\n> …\n")
                                for ln in delta.split("\n"):
                                    ln = ln.strip()
                                    if ln.startswith(">") and len(ln) < 120:
                                        status_lines.append(ln.lstrip("> ").strip())
                            elif t == "TOOL_CALL_START":
                                current = {
                                    "id": evt.get("toolCallId", "") or str(uuid.uuid4()),
                                    "name": evt.get("toolCallName", "") or "",
                                    "args_buf": "",
                                }
                            elif t == "TOOL_CALL_ARGS":
                                if current is not None:
                                    current["args_buf"] += evt.get("delta", "") or ""
                            elif t == "TOOL_CALL_END":
                                if current is not None:
                                    try:
                                        args = json.loads(current["args_buf"]) if current["args_buf"] else {}
                                    except json.JSONDecodeError:
                                        args = {"_raw": current["args_buf"]}
                                    tool_calls.append(
                                        ToolCall(id=current["id"], name=current["name"], args=args)
                                    )
                                    current = None
                            elif t == "STATE_SNAPSHOT":
                                snap = evt.get("snapshot") or {}
                                conv_id = snap.get("conversation_id") or conv_id
                            elif t == "RUN_ERROR":
                                error = evt.get("message", "Unknown error")
        except Exception as e:
            error = f"{type(e).__name__}: {e}"

        self.conversation_id = conv_id
        turn = TurnResult(
            role=role,
            sent=sent_preview,
            agent_text="".join(full_text),
            tool_calls=tool_calls,
            elapsed=time.time() - t0,
            error=error,
            status_lines=status_lines,
        )
        self.turns.append(turn)
        return turn

    async def send_user(self, text: str) -> TurnResult:
        msg = [{"role": "user", "content": text}]
        return await self._send(msg, text, role="user")

    async def send_tool_response(self, text: str, tool_call_id: str) -> TurnResult:
        """Send a HITL response exactly like CopilotKit's respond() would."""
        msg = [{
            "role": "tool",
            "content": text,
            "tool_call_id": tool_call_id,
        }]
        return await self._send(msg, text, role="tool")

    async def get_bp_snapshot(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.get(f"{BASE}/debug/bp/{self.bp_id}/export")
            return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}


# ── User Policies (exactly what the widget's respond() emits) ─────────

class UserPolicy:
    """Scripted user that drives a conversation and responds to HITL calls."""

    def __init__(
        self,
        scripted_messages: List[str],
        on_choice: Optional[Callable[[Dict[str, Any]], str]] = None,
        on_action: Optional[Callable[[Dict[str, Any]], str]] = None,
        on_assumptions: Optional[Callable[[Dict[str, Any]], str]] = None,
    ):
        self._queue = list(scripted_messages)
        self._on_choice = on_choice or default_on_choice
        self._on_action = on_action or default_on_action
        self._on_assumptions = on_assumptions or default_on_assumptions

    def has_more(self) -> bool:
        return bool(self._queue)

    def next_user_message(self) -> Optional[str]:
        return self._queue.pop(0) if self._queue else None

    def answer_hitl(self, tc: ToolCall) -> str:
        if tc.name == "ask_user_choice":
            return self._on_choice(tc.args)
        if tc.name == "confirm_action":
            return self._on_action(tc.args)
        if tc.name == "confirm_assumptions":
            return self._on_assumptions(tc.args)
        return "approved"


def default_on_choice(args: Dict[str, Any]) -> str:
    """Pick the first option — mirrors clicking button #1 in the widget."""
    opts = args.get("options") or []
    return opts[0] if opts else "yes"


def default_on_action(args: Dict[str, Any]) -> str:
    """Always approve — mirrors clicking the green Approve button."""
    return "approved"


def default_on_assumptions(args: Dict[str, Any]) -> str:
    """Approve all with no modifications."""
    return "approved"


def pick_option_matching(substr: str) -> Callable[[Dict[str, Any]], str]:
    """Build a choice handler that picks the first option containing `substr` (case-insensitive)."""
    def _pick(args: Dict[str, Any]) -> str:
        opts = args.get("options") or []
        low = substr.lower()
        for o in opts:
            if low in str(o).lower():
                return o
        return opts[0] if opts else ""
    return _pick


def pick_option_index(n: int) -> Callable[[Dict[str, Any]], str]:
    """Pick option #n (0-based)."""
    def _pick(args: Dict[str, Any]) -> str:
        opts = args.get("options") or []
        if 0 <= n < len(opts):
            return opts[n]
        return opts[0] if opts else ""
    return _pick


def action_modify(feedback: str) -> Callable[[Dict[str, Any]], str]:
    """Respond to confirm_action with 'modify: <feedback>'."""
    def _h(args: Dict[str, Any]) -> str:
        return f"modify: {feedback}"
    return _h


# ── Use-case runner ───────────────────────────────────────────────────

async def create_test_env(name: str, company: str, industry: str) -> tuple[str, str]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r1 = await c.post(
            f"{BASE}/entrepreneurs/",
            json={"name": name, "company": company, "industry": industry},
        )
        r1.raise_for_status()
        eid = r1.json()["id"]
        r2 = await c.post(
            f"{BASE}/entrepreneurs/{eid}/business-plans",
            json={"title": f"{company} Business Plan"},
        )
        r2.raise_for_status()
        bp_id = r2.json()["id"]
    return eid, bp_id


def dump_full_transcript(uc_id: str, client: ChatClient, bp: Dict[str, Any]) -> str:
    """Write a full conversation + full BP content to a file; return path."""
    path = f"/tmp/{uc_id}_full.md"
    lines: List[str] = []
    lines.append(f"# Full transcript — {uc_id}\n")
    lines.append(f"Conversation id: `{client.conversation_id}`\n")
    lines.append(f"Total turns: {len(client.turns)}\n\n")

    for i, t in enumerate(client.turns, 1):
        role_tag = "USER" if t.role == "user" else "TOOL (HITL reply)"
        lines.append(f"## Turn {i} — {role_tag}")
        lines.append(f"\n**Sent:** {t.sent}\n")
        lines.append(f"**Agent ({len(t.agent_text)} chars, {t.elapsed:.1f}s):**\n")
        lines.append("```\n" + (t.agent_text or "<no text>") + "\n```\n")
        if t.tool_calls:
            lines.append(f"**Tool calls ({len(t.tool_calls)}):**\n")
            for tc in t.tool_calls:
                lines.append(f"- `{tc.name}` id=`{tc.id}`")
                lines.append(f"  ```json\n  {json.dumps(tc.args, indent=2)}\n  ```")
        if t.error:
            lines.append(f"\n**ERROR:** {t.error}\n")
        lines.append("\n---\n")

    lines.append("\n# Full BP content\n")
    for sec in bp.get("sections", []) or []:
        lines.append(f"\n## Section: {sec.get('name')}\n")
        cards = sec.get("cards", []) or []
        if not cards:
            lines.append("_empty_\n")
            continue
        for c in cards:
            lines.append(f"\n### {c.get('title', '')}\n")
            lines.append(c.get("content_md") or "_(no content)_")
            lines.append("\n")

    with open(path, "w") as f:
        f.write("\n".join(lines))
    return path


async def run_conversation(
    client: ChatClient,
    policy: UserPolicy,
    max_total_turns: int = 40,
    max_hitl_chain: int = 10,
    verbose: bool = True,
) -> None:
    """Drive the conversation: user message → resolve HITL chain → next user message → …"""
    turn_idx = 0
    while policy.has_more() and turn_idx < max_total_turns:
        user_msg = policy.next_user_message()
        if user_msg is None:
            break
        turn_idx += 1
        if verbose:
            print(f"\n── Turn {turn_idx} [USER] ─────────────────────────────")
            print(f"  {user_msg[:200]}")
        turn = await client.send_user(user_msg)
        if verbose:
            _print_turn(turn)
        if turn.error:
            print(f"  !! ERROR: {turn.error}")
            return

        # Resolve any HITL chain before moving to the next scripted user message
        chain = 0
        while chain < max_hitl_chain:
            pending = turn.pending_hitl
            if not pending:
                break
            reply = policy.answer_hitl(pending)
            chain += 1
            turn_idx += 1
            if verbose:
                print(f"\n── Turn {turn_idx} [HITL:{pending.name} → respond()] ─")
                print(f"  Reply: {reply[:200]}")
            turn = await client.send_tool_response(reply, pending.id)
            if verbose:
                _print_turn(turn)
            if turn.error:
                print(f"  !! ERROR: {turn.error}")
                return


def _print_turn(turn: TurnResult) -> None:
    print(f"  [AGENT] {len(turn.agent_text)} chars, {len(turn.tool_calls)} tool calls, {turn.elapsed:.1f}s")
    # Short agent text preview
    preview = turn.agent_text.strip().replace("\n", " ")[:220]
    if preview:
        print(f"  Preview: {preview}")
    # Status activity
    if turn.status_lines:
        unique = []
        for s in turn.status_lines:
            if s not in unique:
                unique.append(s)
        print(f"  Activity: {' · '.join(unique[:6])}")
    # Tool calls
    for tc in turn.tool_calls:
        if tc.name in HITL_TOOLS:
            if tc.name == "ask_user_choice":
                q = (tc.args.get("question") or "").strip()[:120]
                opts = tc.args.get("options") or []
                print(f"  HITL ask_user_choice: {q}")
                for i, o in enumerate(opts):
                    print(f"     {i + 1}. {str(o)[:100]}")
            elif tc.name == "confirm_action":
                print(f"  HITL confirm_action: {tc.args.get('title', '')}")
                summary = (tc.args.get("summary") or "")[:160]
                print(f"     {summary}")
            elif tc.name == "confirm_assumptions":
                print(f"  HITL confirm_assumptions: {tc.args.get('title', '')}")
                for a in (tc.args.get("assumptions") or [])[:6]:
                    print(f"     - {a.get('name', '?')} = {a.get('value', '?')} ({a.get('source', '?')})")
        else:
            # Non-HITL tool — show a compact line
            print(f"  Tool: {tc.name}")


# ── Reporting ─────────────────────────────────────────────────────────

def report(uc_id: str, desc: str, client: ChatClient, bp: Dict[str, Any]) -> Dict[str, Any]:
    print("\n" + "=" * 70)
    print(f"REPORT: {uc_id} — {desc}")
    print("=" * 70)

    user_turns = sum(1 for t in client.turns if t.role == "user")
    hitl_turns = sum(1 for t in client.turns if t.role == "tool")
    total_tool_calls = sum(len(t.tool_calls) for t in client.turns)
    total_hitl_calls = sum(sum(1 for tc in t.tool_calls if tc.name in HITL_TOOLS) for t in client.turns)
    wall = sum(t.elapsed for t in client.turns)
    errors = [t.error for t in client.turns if t.error]

    print(f"\nConversation: {user_turns} user msg + {hitl_turns} HITL responses = {len(client.turns)} total turns")
    print(f"Tool calls: {total_tool_calls} total, {total_hitl_calls} HITL")
    print(f"Wall time:  {wall:.1f}s total ({wall / max(len(client.turns), 1):.1f}s avg/turn)")
    if errors:
        print(f"Errors: {len(errors)}")
        for e in errors:
            print(f"  - {e}")

    # BP snapshot
    stats = bp.get("stats", {}) if bp else {}
    print(f"\nBP result: {stats.get('total_cards', 0)} cards · "
          f"{stats.get('total_chars', 0):,} chars · "
          f"{stats.get('sections_with_content', 0)} sections filled / "
          f"{stats.get('sections_empty', 0)} empty")
    for sec in bp.get("sections", []) or []:
        cards = sec.get("cards", []) or []
        if cards:
            s = sum(c.get("char_count", 0) for c in cards)
            print(f"  [{sec.get('name')}] {len(cards)} card · {s:,} chars")
            for c in cards[:4]:
                print(f"       - \"{c.get('title', '')[:60]}\" ({c.get('char_count', 0)} chars)")
        else:
            print(f"  [{sec.get('name')}] (empty)")

    # Quality signals
    issues: List[str] = []
    if not total_hitl_calls:
        issues.append("No HITL tool calls observed — agent did not consult the user interactively.")
    # Leakage check
    for sec in bp.get("sections", []) or []:
        for c in sec.get("cards", []) or []:
            txt = (c.get("content_md") or "").lower()
            leaks = [w for w in ("would you like", "shall i proceed", "next steps for you", "data i need") if w in txt]
            if leaks:
                issues.append(f"[LEAK] Card \"{c.get('title')}\" has conversational leakage: {leaks}")
            vague = [w for w in ("world-class", "cutting-edge", "industry-leading", "several billion") if w in txt]
            if vague:
                issues.append(f"[VAGUE] Card \"{c.get('title')}\" uses vague claims: {vague}")

    if issues:
        print("\nIssues:")
        for i in issues:
            print(f"  - {i}")
    else:
        print("\nQuality: no obvious issues detected.")

    return {
        "uc_id": uc_id,
        "user_turns": user_turns,
        "hitl_turns": hitl_turns,
        "total_tool_calls": total_tool_calls,
        "total_hitl_calls": total_hitl_calls,
        "total_chars": stats.get("total_chars", 0),
        "total_cards": stats.get("total_cards", 0),
        "sections_filled": stats.get("sections_with_content", 0),
        "sections_empty": stats.get("sections_empty", 0),
        "errors": errors,
        "issues": issues,
        "wall_seconds": wall,
    }


# ── Use Cases ─────────────────────────────────────────────────────────

USE_CASES: Dict[str, Dict[str, Any]] = {}


def use_case(uc_id: str, desc: str):
    def deco(fn):
        USE_CASES[uc_id] = {"fn": fn, "desc": desc}
        return fn
    return deco


@use_case("uc_trading_deep", "Crypto trading bot, seed raise — 8 user msgs, full BP drive")
async def uc_trading_deep() -> Dict[str, Any]:
    eid, bp_id = await create_test_env("Ahmed Al-Rasheed", "AIPHA Trading", "Prop Trading / Crypto")
    client = ChatClient(eid, bp_id)

    policy = UserPolicy(
        scripted_messages=[
            # 1. Opening — concrete numbers, raise target
            "I run AIPHA Trading. Quant trading on Binance + Bybit perpetuals. "
            "6-month live track record with $50K of my own capital, averaging 0.18%/day, "
            "max drawdown 4.8%, Sharpe ~2.1. I want a business plan to raise a $500K seed.",

            # 2. Business model follow-up (agent typically asks revenue model + target customer)
            "Model: managed accounts + 2/20 performance fee. Minimum ticket $50K. "
            "Target clients: HNW individuals and small crypto-native family offices in MENA and EU. "
            "I want to onboard 10 clients in year 1, 40 clients by year 3.",

            # 3. Team & ops
            "Team today: just me. I'm ex-Citadel risk engineer, 9 years. "
            "With the seed I'll hire: 1 senior dev (infra/latency), 1 quant researcher, 1 compliance officer. "
            "Custody will be Fireblocks + institutional exchange sub-accounts.",

            # 4. Moat / differentiation
            "Edge is a proprietary orderbook-imbalance signal fused with funding-rate arbitrage. "
            "We DON'T use leverage >3x. We're regulated path: applying for VARA (Dubai) in month 6.",

            # 5. Financial ask
            "$500K seed in exchange for 15% equity. Use of funds: 50% engineering hires, "
            "20% compliance+legal (VARA), 20% infra (co-lo, market data), 10% working capital.",

            # 6. Approve moving to content generation
            "Yes, proceed. Draft the executive summary and market sections first.",

            # 7. Ask for financials
            "Now build the financial projections: 3 years, monthly for year 1 then quarterly. "
            "AUM growth from $500K to $25M by end of year 3 is my target.",

            # 8. Final
            "Wrap up the plan. Make sure risk and compliance sections are thorough.",
        ],
        on_choice=default_on_choice,
        on_action=default_on_action,
        on_assumptions=default_on_assumptions,
    )

    await run_conversation(client, policy, max_total_turns=50)
    bp = await client.get_bp_snapshot()
    path = dump_full_transcript("uc_trading_deep", client, bp)
    print(f"Full transcript: {path}")
    return report("uc_trading_deep", USE_CASES["uc_trading_deep"]["desc"], client, bp)


@use_case("uc_saas_deep", "B2B SaaS, data sync platform, seed — 7 user msgs with modify flow")
async def uc_saas_deep() -> Dict[str, Any]:
    eid, bp_id = await create_test_env("Priya Menon", "DataSync", "Enterprise SaaS")
    client = ChatClient(eid, bp_id)

    # Modify on the first confirm_action, then approve going forward
    modify_then_approve_state = {"count": 0}

    def smart_action(args: Dict[str, Any]) -> str:
        modify_then_approve_state["count"] += 1
        if modify_then_approve_state["count"] == 1:
            return "modify: include a specific competitor comparison with Fivetran and Airbyte"
        return "approved"

    policy = UserPolicy(
        scripted_messages=[
            # 1. Intro
            "I'm building DataSync — a B2B data synchronisation platform for mid-market "
            "enterprises (200-2000 employees). Pre-revenue, MVP live, 12 design partners "
            "paying $500/mo each for early access. Raising a $2M seed.",

            # 2. Problem / ICP
            "Our ICP: RevOps and data teams at SaaS companies $20M-$200M ARR. "
            "They have Salesforce, HubSpot, Snowflake, Postgres, and 10+ smaller SaaS tools. "
            "Current options (Fivetran, Airbyte, Workato) are too expensive or too complex.",

            # 3. Product
            "Product: real-time bi-directional sync between 80+ SaaS apps and data warehouses. "
            "No-code UI. Self-serve onboarding. We compete on price ($400-$1200/mo vs $5K+ from Fivetran) "
            "and time-to-value (30 min vs 2 weeks).",

            # 4. Traction
            "Traction: 12 paying design partners ($6K MRR), 180 signups on waitlist, "
            "3 enterprise logos in paid pilot (Ramp, Vercel, Linear — NDA). "
            "Churn is 0%. NPS 72.",

            # 5. Team + use of funds
            "Team: 2 co-founders (me CEO ex-Segment, CTO ex-Airbyte), 1 founding engineer. "
            "$2M use of funds: 4 engineers + 1 designer + 1 GTM hire over 18 months; "
            "target metrics: $500K ARR and 100 paying customers by month 18.",

            # 6. Approve
            "Yes, proceed with drafting.",

            # 7. Follow-up — ask about go-to-market specifics
            "Also add a detailed pricing page and channel strategy (PLG + outbound + partnerships).",
        ],
        on_choice=default_on_choice,
        on_action=smart_action,  # modify first, then approve
        on_assumptions=default_on_assumptions,
    )

    await run_conversation(client, policy, max_total_turns=50)
    bp = await client.get_bp_snapshot()
    path = dump_full_transcript("uc_saas_deep", client, bp)
    print(f"Full transcript: {path}")
    return report("uc_saas_deep", USE_CASES["uc_saas_deep"]["desc"], client, bp)


@use_case("uc_realestate_deep", "Existing real-estate agency, multi-market expansion — 6 user msgs")
async def uc_realestate_deep() -> Dict[str, Any]:
    eid, bp_id = await create_test_env("David Romero", "HomePrime Realty", "Real Estate")
    client = ChatClient(eid, bp_id)

    policy = UserPolicy(
        scripted_messages=[
            "I run HomePrime Realty in Miami. 3 years old, 15 agents, $1.2M revenue last year, "
            "average deal size $780K, average commission 3%, GCI $28K per agent/month. "
            "I want to raise $2M growth capital to open 3 more offices in Orlando, Tampa, Fort Lauderdale.",

            "Unit economics: CAC per agent hire = $8K (onboarding + tools). "
            "Agent productivity ramps to break-even at month 4. "
            "Target: 50 agents across 4 cities by end of year 2.",

            "Revenue mix: 80% residential transactions, 15% commercial, 5% property management. "
            "We plan to launch an iBuyer experiment in Orlando in year 2 — needs $500K of the raise allocated.",

            "Approved to start drafting. Executive summary, market, operations, then financials.",

            "Build the financial model: year 1 monthly, years 2-3 quarterly. "
            "Conservative scenario assumes 30% fewer transactions than target.",

            "Wrap it up — risk section should cover interest-rate sensitivity and agent attrition.",
        ],
    )

    await run_conversation(client, policy, max_total_turns=40)
    bp = await client.get_bp_snapshot()
    return report("uc_realestate_deep", USE_CASES["uc_realestate_deep"]["desc"], client, bp)


# ── Investor Pack (Excel + Word + PDF) driver ─────────────────────────

async def drive_investor_pack(
    client: ChatClient,
    *,
    poll_interval: int = EXPORT_POLL_INTERVAL,
    max_wait: int = EXPORT_MAX_WAIT,
    verbose: bool = True,
) -> Dict[str, Any]:
    """Exercise the Investor Pack endpoint end-to-end.

    Posts to /export/business-plan/{bp_id}/investor-pack, polls the job until
    terminal (complete|failed), and returns a compact summary including the
    list of produced artifacts and the path to the review log in the Data Room.
    """
    start = time.time()
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        resp = await c.post(f"{BASE}/export/business-plan/{client.bp_id}/investor-pack")
        if resp.status_code not in (200, 202):
            return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
        job_id = resp.json()["job_id"]
        if verbose:
            print(f"\n── Investor Pack queued — job_id={job_id}")

        last_status = None
        while True:
            elapsed = time.time() - start
            if elapsed > max_wait:
                return {"success": False, "error": f"timeout after {elapsed:.0f}s", "job_id": job_id}

            r = await c.get(f"{BASE}/export/jobs/{job_id}")
            if r.status_code != 200:
                return {"success": False, "error": f"job GET {r.status_code}", "job_id": job_id}
            j = r.json()
            status = j.get("status")
            step = j.get("step")
            progress = j.get("progress")
            tag = f"{status} {progress}% {step}"
            if tag != last_status:
                if verbose:
                    print(f"    [{elapsed:6.1f}s] {tag}")
                last_status = tag
            if status in ("complete", "failed"):
                return {
                    "success": status == "complete",
                    "job_id": job_id,
                    "status": status,
                    "error": j.get("error"),
                    "folder_path": j.get("folder_path"),
                    "files": j.get("files", []),
                    "started_at": j.get("started_at"),
                    "finished_at": j.get("finished_at"),
                    "wall_seconds": elapsed,
                }
            await asyncio.sleep(poll_interval)


def export_report(uc_id: str, result: Dict[str, Any]) -> None:
    """Pretty-print the investor-pack result inline with the report."""
    print(f"\n── INVESTOR PACK [{uc_id}]")
    if not result.get("success"):
        print(f"    ❌ {result.get('status', 'failed')}: {result.get('error')}")
        return
    print(f"    ✅ complete in {result.get('wall_seconds', 0):.0f}s")
    print(f"    Folder: {result.get('folder_path')}")
    for f in result.get("files") or []:
        size = f.get("file_size") or 0
        kb = size / 1024 if size else 0
        print(f"      - {f.get('name'):30s}  {kb:>7.1f} KB")


# ── Long combined run (F3) ────────────────────────────────────────────

@use_case(
    "uc_long_multiturn",
    "Long multi-turn: SaaS flow + post-gen edits + investor pack — stress test",
)
async def uc_long_multiturn() -> Dict[str, Any]:
    """
    Exercises the full platform: initial conversation, one modify-then-approve
    cycle, a mid-flow assumption update (to test re-propagation), and a final
    investor-pack generation (Excel + Word + PDF).
    """
    eid, bp_id = await create_test_env("Imane Zerkouk", "VectorFlow", "AI Infrastructure")
    client = ChatClient(eid, bp_id)

    # One targeted modify on the first confirm_action, then approve going forward
    state = {"modify_count": 0}

    def smart_action(args: Dict[str, Any]) -> str:
        state["modify_count"] += 1
        if state["modify_count"] == 1:
            return (
                "modify: include a dedicated Risk Factors section AND a concrete "
                "milestones plan with month-by-month targets for year 1"
            )
        return "approved"

    policy = UserPolicy(
        scripted_messages=[
            # 1. Opening
            "Building VectorFlow — a managed vector-database platform for ML teams. "
            "Pre-revenue, 6 design partners paying $1,500/mo each for early access. "
            "Founded 18 months ago. Raising a $3M seed.",
            # 2. ICP + product
            "ICP: ML engineering teams at Series A–C SaaS companies (50–500 engineers). "
            "Product: managed vector DB with embeddings-as-a-service, auto-shard, "
            "99.99% SLA, SOC2 Type 2. Competes with Pinecone, Weaviate Cloud.",
            # 3. Pricing + traction
            "Pricing: $1.5K/mo starter (up to 50M vectors), $5K/mo growth, custom enterprise. "
            "Traction: 6 paying design partners, 320 waitlist signups, 2 enterprise "
            "pilots (names under NDA). Churn 0% so far. ARR $108K.",
            # 4. Team + use of funds
            "Team: 2 co-founders (CEO ex-Databricks, CTO ex-Pinecone), 3 engineers, "
            "1 DevRel. $3M seed use: 40% engineering (5 more eng), 25% GTM "
            "(2 AEs + marketing), 15% infra + SOC2, 10% legal + ops, 10% runway buffer. "
            "Target: $1.5M ARR and 60 paying customers by month 18.",
            # 5. Approve the outline (first modify gets caught by smart_action)
            "Yes, proceed with drafting.",
            # 6. Mid-flow clarification → tests re-propagation
            "Actually scratch the $1.5M ARR target — we're now aiming for $2.2M ARR and "
            "80 customers by month 18. Higher because we just closed a $12K/mo enterprise "
            "pilot that we didn't count before.",
            # 7. Continue
            "Now the financials: 3-year projection, monthly for year 1 then quarterly.",
            # 8. Wrap
            "Wrap it up. Make sure the risk section covers infra outages, competition "
            "from hyperscalers (AWS OpenSearch), and key-person dependency on the CTO.",
        ],
        on_choice=default_on_choice,
        on_action=smart_action,
        on_assumptions=default_on_assumptions,
    )

    await run_conversation(client, policy, max_total_turns=60)
    bp = await client.get_bp_snapshot()
    uc_id = "uc_long_multiturn"
    desc = USE_CASES[uc_id]["desc"]
    # Standard BP-quality report first
    base_report = report(uc_id, desc, client, bp)

    # Then the investor pack
    pack_result = await drive_investor_pack(client, verbose=True)
    export_report(uc_id, pack_result)

    # Merge into the return summary
    base_report["investor_pack"] = {
        "success": pack_result.get("success"),
        "status": pack_result.get("status"),
        "folder_path": pack_result.get("folder_path"),
        "files": [
            {"name": f.get("name"), "size_kb": round((f.get("file_size") or 0) / 1024, 1)}
            for f in pack_result.get("files") or []
        ],
        "wall_seconds": pack_result.get("wall_seconds"),
        "error": pack_result.get("error"),
    }
    # Save full transcript for audit
    path = dump_full_transcript(uc_id, client, bp)
    print(f"\nFull transcript: {path}")
    return base_report


# ── Main ──────────────────────────────────────────────────────────────

async def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    selected = list(USE_CASES.keys()) if target == "all" else [target]
    if any(s not in USE_CASES for s in selected):
        print(f"Unknown use case(s). Available: {', '.join(USE_CASES.keys())}, all")
        return

    summary: List[Dict[str, Any]] = []
    for uc_id in selected:
        print(f"\n{'#' * 70}")
        print(f"# Running {uc_id}")
        print(f"{'#' * 70}")
        try:
            result = await USE_CASES[uc_id]["fn"]()
        except Exception as e:
            print(f"!! Use case crashed: {type(e).__name__}: {e}")
            result = {"uc_id": uc_id, "crash": str(e)}
        summary.append(result)

    print("\n" + "=" * 70)
    print("OVERALL SUMMARY")
    print("=" * 70)
    for s in summary:
        if "crash" in s:
            print(f"  {s['uc_id']}: CRASH — {s['crash']}")
            continue
        issues = len(s.get("issues", []))
        err = len(s.get("errors", []))
        print(
            f"  {s['uc_id']}: {s.get('total_cards', 0):>3} cards, "
            f"{s.get('total_chars', 0):>6,} chars, "
            f"{s.get('sections_filled', 0)}/{s.get('sections_filled', 0) + s.get('sections_empty', 0)} sections, "
            f"{s.get('total_hitl_calls', 0)} HITL, "
            f"{s.get('wall_seconds', 0):.0f}s  "
            f"[{err} errors, {issues} quality issues]"
        )


if __name__ == "__main__":
    asyncio.run(main())
