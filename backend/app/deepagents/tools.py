"""
LangChain @tool wrappers around existing SkillRegistry tools.

These thin wrappers let Deep Agents call existing skills
as standard LangChain tools.
"""

import json
import logging
from typing import Optional, Dict, Any, List

from langchain_core.tools import tool
from langgraph.types import interrupt

from app.skills import get_skill_registry

logger = logging.getLogger(__name__)


async def _exec(tool_name: str, **kwargs) -> str:
    """Execute a skill tool and return a string result with validation."""
    registry = get_skill_registry()
    result = await registry.execute_tool(tool_name, **kwargs)

    if result.status == "success":
        data = result.data
        if isinstance(data, dict):
            # Surface provenance markers to the agent
            provenance = data.get("_provenance", "")
            prefix = f"[Source: {provenance}] " if provenance else ""
            return prefix + json.dumps(data, indent=2, default=str)
        return str(data) if data else "Success"

    if result.status == "partial":
        # Data exists but has quality issues — agent MUST inform user
        warning = (
            f"⚠️ WARNING: {result.message}\n"
        )
        if result.errors:
            warning += f"Issues: {'; '.join(str(e) for e in result.errors)}\n"
        warning += "You MUST inform the user about these issues before using this data.\n\n"
        data_str = ""
        if result.data:
            data_str = json.dumps(result.data, indent=2, default=str) if isinstance(result.data, dict) else str(result.data)
        return warning + data_str

    # Failure — agent must NOT fabricate replacement data
    msg = getattr(result, 'message', '') or ''
    errors = getattr(result, 'errors', []) or []
    error_detail = msg or '; '.join(str(e) for e in errors)
    return f"❌ TOOL FAILED: {error_detail}. Do NOT fabricate data — tell the user what happened and ask them to provide the information."


# ---------------------------------------------------------------------------
# Research tools
# ---------------------------------------------------------------------------

@tool
async def conduct_market_research(
    industry: str,
    company_name: str,
    gaps: Optional[List[str]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """Conduct comprehensive market research for an industry and company.

    Returns market size, growth rate, competitors, trends, and pricing benchmarks.
    """
    return await _exec(
        "conduct_market_research",
        industry=industry,
        company_name=company_name,
        gaps=gaps,
        context=context or {},
    )


@tool
async def research_competitors(
    industry: str,
    company_name: str,
    count: int = 5,
) -> str:
    """Research competitors in a specific industry. Returns competitor profiles."""
    return await _exec(
        "research_competitors",
        industry=industry,
        company_name=company_name,
        count=count,
    )


@tool
async def research_pricing(
    industry: str,
    product_type: Optional[str] = None,
) -> str:
    """Research pricing benchmarks in an industry."""
    return await _exec(
        "research_pricing",
        industry=industry,
        product_type=product_type,
    )


# ---------------------------------------------------------------------------
# Document extraction tools
# ---------------------------------------------------------------------------

@tool
async def extract_from_documents(
    documents: List[Dict[str, str]],
) -> str:
    """Extract and merge data from multiple uploaded documents.

    Each document should have {file_path, filename}.
    Returns structured extracted data (company, industry, team, product, financial, market).
    """
    return await _exec("extract_from_documents", documents=documents)


# ---------------------------------------------------------------------------
# Methodology tools
# ---------------------------------------------------------------------------

@tool
async def classify_business(
    industry: str,
    business_model: str,
    description: Optional[str] = None,
) -> str:
    """Classify a business type (saas, startup, retail, manufacturing, services).

    Returns the business type with key metrics and financial approach.
    """
    return await _exec(
        "classify_business",
        industry=industry,
        business_model=business_model,
        description=description,
    )


@tool
async def build_methodology(
    context: Dict[str, Any],
    revision_feedback: Optional[Dict[str, Any]] = None,
) -> str:
    """Build a complete financial methodology with assumptions and key metrics.

    Context should include industry, business_model, extracted_data, research_data.
    """
    return await _exec(
        "build_methodology",
        context=context,
        revision_feedback=revision_feedback,
    )


@tool
async def identify_data_gaps(
    context: Dict[str, Any],
) -> str:
    """Identify missing data that would improve the financial methodology."""
    return await _exec("identify_data_gaps", context=context)


# ---------------------------------------------------------------------------
# Review tools
# ---------------------------------------------------------------------------

@tool
async def review_methodology(
    methodology: Dict[str, Any],
    extracted_data: Optional[Dict[str, Any]] = None,
    research_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Review a financial methodology for correctness and completeness.

    Returns structured feedback with approval status.
    """
    return await _exec(
        "review_methodology",
        methodology=methodology,
        extracted_data=extracted_data,
        research_data=research_data,
    )


@tool
async def review_excel(
    generation_code: Dict[str, Any],
    methodology: Dict[str, Any],
) -> str:
    """Review Excel generation code and output for correctness."""
    return await _exec(
        "review_excel",
        generation_code=generation_code,
        methodology=methodology,
    )


# ---------------------------------------------------------------------------
# Excel tools
# ---------------------------------------------------------------------------

@tool
async def generate_excel_model(
    methodology: Dict[str, Any],
    bp_id: str,
    company_name: Optional[str] = None,
    industry: Optional[str] = None,
    feedback: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate an Excel financial model from methodology and business context."""
    return await _exec(
        "generate_excel_model",
        methodology=methodology,
        bp_id=bp_id,
        company_name=company_name,
        industry=industry,
        feedback=feedback,
    )


# ---------------------------------------------------------------------------
# Neo4j structural tools (beyond file ops)
# ---------------------------------------------------------------------------

@tool
async def read_bp_structure(bp_id: str) -> str:
    """Read the full structure of a business plan including all tabs and cards.

    Returns the complete tab/card tree with content previews.
    """
    return await _exec("read_bp_structure", bp_id=bp_id)


@tool
async def delete_card(card_id: str) -> str:
    """Delete a card from the business plan."""
    return await _exec("delete_card", card_id=card_id)


# ---------------------------------------------------------------------------
# HITL (Human-in-the-Loop) tools — created as closures over the backend
# so they can track interaction state (how many times user was asked).
# ---------------------------------------------------------------------------

HITL_TOOL_NAMES = ["ask_user_choice", "confirm_action", "confirm_assumptions"]


def _make_hitl_tools(backend=None):
    """Create HITL tools that SUSPEND the graph via LangGraph interrupt().

    On first call: raises GraphInterrupt with the question payload → graph pauses,
    streaming ends with RUN_FINISHED, frontend widget renders options.
    On resume (Command(resume=<user_reply>)): tool returns the user's reply string.
    """

    @tool
    def ask_user_choice(
        question: str,
        options: List[str],
        context: Optional[str] = None,
    ) -> str:
        """Present a question with multiple options for the user to choose from.

        Use this when you need the user to make a decision.
        The user sees interactive buttons and can also type a custom response.
        Graph suspends here until the user responds.
        """
        if backend:
            backend.record_hitl_call()
        reply = interrupt({
            "kind": "ask_user_choice",
            "question": question,
            "options": options,
            "context": context,
        })
        return f"User replied: {reply}"

    @tool
    def confirm_action(
        title: str,
        summary: str,
        details: Optional[List[str]] = None,
    ) -> str:
        """Request user approval before a significant action.

        Use before writing sections or making major changes. Graph suspends until
        the user approves, requests modifications, or rejects.
        """
        if backend:
            backend.record_hitl_call()
        reply = interrupt({
            "kind": "confirm_action",
            "title": title,
            "summary": summary,
            "details": details or [],
        })
        return f"User decision: {reply}"

    @tool
    def confirm_assumptions(
        title: str,
        assumptions: List[Dict[str, str]],
    ) -> str:
        """Present financial assumptions for user confirmation.

        Use BEFORE build_methodology or generate_excel_model.
        Each assumption: name, value, source (USER/RESEARCH/ESTIMATED).
        Graph suspends until the user approves/rejects/modifies.
        """
        if backend:
            backend.record_hitl_call()
        reply = interrupt({
            "kind": "confirm_assumptions",
            "title": title,
            "assumptions": assumptions,
        })
        return f"User decision: {reply}"

    return [ask_user_choice, confirm_action, confirm_assumptions]


# ---------------------------------------------------------------------------
# External search tools (web + maps) — closure over actor_key for budgeting
# ---------------------------------------------------------------------------


def _make_search_tools(actor_key: str) -> list:
    """Return web + maps tools scoped to a specific actor's daily budget.

    When `settings.use_kimi_native_search` is on AND no Tavily key is
    configured, skip the Tavily-backed `search_web` / `search_competitors`
    wrappers entirely — Kimi's native `$web_search` covers that surface
    and exposing two parallel tools confuses the model (it tends to
    second-guess the native result and try Tavily, which then fails).
    Maps tools are always returned because Kimi has no native equivalent.
    """
    from app.core.config import settings
    from app.core.llm_provider import get_active_provider
    from app.skills.web_search_skill import (
        WebSearchError,
        search_competitors as _search_competitors_skill,
        search_web as _search_web_skill,
    )
    from app.skills.maps_skill import (
        MapsError,
        get_place_details as _get_place_details_skill,
        search_places_nearby as _search_places_nearby_skill,
    )

    # Expose the Tavily-backed web tools when the active provider has no native
    # web search (e.g. GLM), or when a Tavily key is explicitly configured.
    expose_tavily = bool(settings.tavily_api_key) or not get_active_provider().supports_native_web_search
    # Maps tools have no fallback — gate strictly on the Google Places
    # key. Exposing them without a key would just produce frustrating
    # "tool not configured" errors mid-conversation (real bug from prod).
    expose_maps = bool(settings.google_places_api_key)

    @tool
    async def search_web(query: str, max_results: int = 5) -> str:
        """Search the public web for up-to-date information.

        Returns up to `max_results` items with title, URL, and snippet.
        ALWAYS cite the URL when reporting any fact from these results
        in your reply to the user. Do NOT invent results — if the search
        returns an error or no hits, say so explicitly.
        """
        try:
            hits = await _search_web_skill(actor_key, query, max_results)
        except WebSearchError as e:
            return f"❌ {e}"
        if not hits:
            return f"No results for {query!r}."
        out = [f"Web results for {query!r} ({len(hits)} hits):"]
        for h in hits:
            out.append(f"\n• {h['title']}\n  {h['url']}\n  {h['snippet']}")
        return "\n".join(out)

    @tool
    async def search_competitors(
        company_name: str,
        industry: Optional[str] = None,
        region: Optional[str] = None,
    ) -> str:
        """Find competitors for a given company. Runs ~3 targeted web
        searches (`<company> competitors`, `<industry> startups <region>`,
        `<company> alternatives`) and dedupes by URL.

        Use BEFORE writing any "Competitive Landscape" card so you don't
        invent competitor names.
        """
        try:
            hits = await _search_competitors_skill(
                actor_key, company_name, industry, region
            )
        except WebSearchError as e:
            return f"❌ {e}"
        if not hits:
            return f"No competitor results found for {company_name!r}."
        out = [
            f"Competitor candidates for {company_name!r} "
            f"({industry or 'no industry'} / {region or 'global'}):"
        ]
        for h in hits:
            out.append(f"\n• {h['title']}\n  {h['url']}\n  {h['snippet']}")
        return "\n".join(out)

    @tool
    async def search_places_nearby(
        query: str,
        address_or_latlng: str,
        radius_m: int = 5000,
    ) -> str:
        """Find physical/local businesses near an address (or 'lat,lng').

        Use for B2C / location-dependent BPs (real estate, retail, food,
        services). Returns name, address, rating, price_level, place_id.
        Use `get_place_details(place_id)` to drill in.
        """
        try:
            res = await _search_places_nearby_skill(
                actor_key, query, address_or_latlng, radius_m
            )
        except MapsError as e:
            return f"❌ {e}"
        loc = res.get("location", {})
        results = res.get("results", [])
        if not results:
            return f"No places found near {loc.get('address')}."
        out = [
            f"Places near {loc.get('address')} matching {query!r} "
            f"({len(results)} hits):"
        ]
        for r in results:
            rating_part = ""
            if r.get("rating") is not None:
                rating_part = f" · {r['rating']}★ ({r.get('user_ratings_total','?')} reviews)"
            out.append(
                f"\n• {r.get('name')} [{r.get('place_id','?')[:12]}…]"
                f"\n  {r.get('address')}{rating_part}"
            )
        return "\n".join(out)

    @tool
    async def get_place_details(place_id: str) -> str:
        """Drill in on a specific place (phone, website, hours, popularity)."""
        try:
            d = await _get_place_details_skill(actor_key, place_id)
        except MapsError as e:
            return f"❌ {e}"
        lines = [f"**{d.get('name')}** — {d.get('address')}"]
        if d.get("phone"):
            lines.append(f"  phone: {d['phone']}")
        if d.get("website"):
            lines.append(f"  website: {d['website']}")
        if d.get("rating") is not None:
            lines.append(
                f"  rating: {d['rating']}★ ({d.get('user_ratings_total','?')})"
            )
        if d.get("price_level") is not None:
            lines.append(f"  price_level: {d['price_level']}/4")
        if d.get("opening_hours_weekday_text"):
            lines.append("  hours:")
            for h in d["opening_hours_weekday_text"]:
                lines.append(f"    {h}")
        if d.get("google_maps_url"):
            lines.append(f"  google_maps: {d['google_maps_url']}")
        return "\n".join(lines)

    out: list = []
    if expose_tavily:
        out.extend([search_web, search_competitors])
    if expose_maps:
        out.extend([search_places_nearby, get_place_details])
    return out


# ---------------------------------------------------------------------------
# Tool collection
# ---------------------------------------------------------------------------

def _make_readiness_tool(bp_id: str):
    """Agent tool: assess investor-readiness of the BP and surface gaps."""

    @tool
    async def check_bp_readiness() -> str:
        """Assess how investor-ready this business plan is right now.

        Returns an overall readiness score (0-100), each section's status
        (missing / thin / solid), the biggest gaps, and any financial
        inconsistencies. Call this after finishing or substantially editing a
        section, then tell the entrepreneur — in your own words — what to work
        on next. Do NOT paste raw JSON to the user.
        """
        from app.services.readiness_service import get_readiness_service

        r = await get_readiness_service().compute_readiness(bp_id)
        lines = [f"BP readiness: {r['overall']}/100 ({r['verdict']})."]
        by_status: dict = {"missing": [], "thin": [], "solid": []}
        for s in r.get("sections", []):
            by_status.setdefault(s["status"], []).append(s["name"])
        if by_status.get("missing"):
            lines.append("MISSING: " + ", ".join(by_status["missing"]))
        if by_status.get("thin"):
            lines.append("THIN (need more depth): " + ", ".join(by_status["thin"]))
        if by_status.get("solid"):
            lines.append("Solid: " + ", ".join(by_status["solid"]))
        for item in r.get("whats_missing", [])[:5]:
            lines.append(f"  - [{item['severity']}] {item['section']}: {item['prompt']}")
        fi = r.get("financial_issues", [])
        if fi:
            lines.append("Financial inconsistencies to FIX:")
            for issue in fi[:5]:
                lines.append(f"  - {issue}")
        return "\n".join(lines)

    return check_bp_readiness


def get_all_bp_tools(backend=None, bp_id: Optional[str] = None) -> list:
    """Return all BP tools for the Deep Agent.

    Args:
        backend: Neo4jStorageBackend instance. HITL tools use it to track
                 interaction state (write guards).
        bp_id: Business plan ID — required to scope data room tools.
    """
    hitl_tools = _make_hitl_tools(backend)

    # Data room tools (scoped to this BP)
    data_room_tools = []
    validator_tools = []
    readiness_tools = []
    if bp_id:
        from app.deepagents.data_room_tools import _make_data_room_tools
        from app.deepagents.validators import _make_validator_tool_async
        data_room_tools = _make_data_room_tools(bp_id)
        validator_tools = [_make_validator_tool_async(bp_id)]
        readiness_tools = [_make_readiness_tool(bp_id)]

    # External search tools (web + maps) — budget-keyed by BP
    search_tools = _make_search_tools(actor_key=f"ent:{bp_id or 'no-bp'}")

    return [
        # External search (web + maps) — call BEFORE drafting any
        # competitor / market / location card
        *search_tools,
        # Research (LLM-only) — kept as fallback when search budget is out
        conduct_market_research,
        research_competitors,
        research_pricing,
        # Document extraction
        extract_from_documents,
        # Methodology & financials
        build_methodology,
        review_methodology,
        review_excel,
        generate_excel_model,
        # Neo4j structural
        delete_card,
        # Data Room (research outputs, supporting docs)
        *data_room_tools,
        # Consistency validator (called after writing financial cards)
        *validator_tools,
        # Readiness engine — "what's missing to be investor-ready"
        *readiness_tools,
        # HITL (renders interactive UI in CopilotKit chat)
        *hitl_tools,
    ]
