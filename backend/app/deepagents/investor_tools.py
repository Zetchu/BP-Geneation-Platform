"""
Investor tool belt for the investor Deep Agent.

All read tools route through `visibility_service.is_visible_to` so the
agent cannot accidentally widen the investor's read scope. Write tools
target only the access layer (request_follow), never BP content.

Capability tools (audit, summarize, draft_memo) are LLM-driven inside
the agent — these tools just bundle the BP content into a single payload
the model can reason over in the next turn. The agent then writes the
analysis itself in the conversation.

P7 (RAG search) and P8 (transform) tools land later — placeholders here
keep the import surface stable.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from langchain_core.tools import tool

from app.agents.neo4j_agent import get_neo4j_agent
from app.services.follow_service import get_follow_service
from app.services.rag_service import get_rag_service
from app.services.transform_service import get_transform_service
from app.services.visibility_service import get_visibility_service

logger = logging.getLogger(__name__)


def build_investor_tools(investor_id: str):
    """Return a list of LangChain @tool functions bound to this investor.

    The closure captures `investor_id` so the LLM cannot pass a different
    one and read someone else's scope.
    """

    @tool
    async def list_visible_bps(limit: int = 50) -> str:
        """List business plans currently visible to this investor.

        Returns BPs that are public, OR followship-tier where the investor
        has an ACTIVE follow on the entrepreneur. Private BPs and follows
        with status pending/denied are filtered out by the access layer.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable — cannot list visible BPs."
        bps = await vsvc.visible_bps_for(investor_id, limit=limit)
        if not bps:
            return (
                "No business plans are visible to you right now. "
                "Public BPs appear automatically; for followship-tier BPs you need "
                "an active follow on the entrepreneur."
            )
        # Compact, model-friendly serialization
        compact = [
            {
                "bp_id": b["id"],
                "title": b["title"],
                "visibility": b["visibility"],
                "entrepreneur_id": b["entrepreneur_id"],
                "entrepreneur_name": b["entrepreneur_name"],
                "company": b.get("company"),
                "industry": b.get("industry"),
                "updated_at": b.get("updated_at"),
            }
            for b in bps
        ]
        return f"Visible BPs ({len(compact)}):\n" + json.dumps(compact, indent=2)

    @tool
    async def read_bp(bp_id: str) -> str:
        """Read the full structure (tabs + cards) of a single BP.

        VISIBILITY-GATED: returns an error if the BP is private OR
        followship-tier without an active follow.

        Use this before auditing, summarising, or drafting any analysis.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            tier = await vsvc.get_bp_visibility(bp_id)
            if tier in (None, "private"):
                return f"❌ Business plan {bp_id} not found or not visible."
            return (
                f"❌ Business plan {bp_id} is followship-tier and you do not "
                f"have an active follow. Use `request_follow` to ask for access."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        # Trim to model-relevant payload
        payload = {
            "bp_id": structure.get("id"),
            "title": structure.get("title"),
            "status": structure.get("status"),
            "visibility": structure.get("visibility"),
            "entrepreneur_name": structure.get("entrepreneur_name"),
            "company": structure.get("company"),
            "tabs": [
                {
                    "name": t["name"],
                    "slug": t.get("slug"),
                    "cards": [
                        {
                            "title": c["title"],
                            "content_md": c.get("content_md", ""),
                        }
                        for c in t.get("cards", [])
                    ],
                }
                for t in structure.get("tabs", [])
            ],
        }
        return json.dumps(payload, indent=2)

    @tool
    async def request_follow(
        entrepreneur_id: str,
        message: Optional[str] = None,
    ) -> str:
        """Request access to an entrepreneur's followship-tier BPs.

        Creates a CAN_VIEW edge with status='pending'. The entrepreneur
        will see the request and choose to accept or deny.
        """
        svc = get_follow_service()
        if not svc.is_available():
            return "❌ Neo4j unavailable."
        rec = await svc.request_follow(
            investor_id=investor_id,
            entrepreneur_id=entrepreneur_id,
            message=message,
        )
        if rec is None:
            return f"❌ Could not find entrepreneur {entrepreneur_id}."
        return (
            f"Follow request sent (status='{rec['status']}'). "
            "The entrepreneur will be notified and can accept or deny."
        )

    @tool
    async def list_my_follows(status: Optional[str] = None) -> str:
        """List the investor's existing follows. Optionally filter by status
        ('pending', 'active', 'denied')."""
        svc = get_follow_service()
        if not svc.is_available():
            return "❌ Neo4j unavailable."
        try:
            rows = await svc.list_follows_for_investor(investor_id, status=status)
        except ValueError as e:
            return f"❌ {e}"
        if not rows:
            return "You have no follows yet."
        compact = [
            {
                "entrepreneur_id": r["entrepreneur_id"],
                "entrepreneur_name": r["entrepreneur_name"],
                "company": r.get("company"),
                "status": r["status"],
                "source": r["source"],
            }
            for r in rows
        ]
        return f"My follows ({len(compact)}):\n" + json.dumps(compact, indent=2)

    @tool
    async def audit_bp(bp_id: str) -> str:
        """Pull the BP and prepare it for an audit pass.

        Returns the BP content plus a structured audit checklist for the
        agent to fill in (problem clarity, market sizing rigor, financial
        plausibility, team fit, risks, asks). The agent should produce a
        line-cited critique referencing the specific tab/card titles it
        draws from.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        return (
            "AUDIT TASK — produce a critical, line-cited review.\n\n"
            "Score each axis 0–10 (10 = excellent), cite the specific card titles\n"
            "you drew from, and flag missing/weak content explicitly.\n\n"
            "Axes:\n"
            "  1. Problem clarity & severity\n"
            "  2. Market sizing rigor (TAM/SAM/SOM)\n"
            "  3. Solution differentiation & defensibility\n"
            "  4. Business model viability (unit economics, GTM)\n"
            "  5. Financial plausibility (assumptions, runway, projections)\n"
            "  6. Team fit & track record\n"
            "  7. Risks & mitigants honesty\n"
            "  8. Ask clarity (size, use of funds, milestones)\n\n"
            "End with: a one-line verdict + 3 specific questions you'd ask the\n"
            "founder before a partner meeting.\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def summarize_bp(bp_id: str, length: str = "medium") -> str:
        """Pull the BP and request a narrative summary at the chosen length.

        length ∈ {short, medium, long}.
            - short  ≈ 60-90 words (deal-flow triage)
            - medium ≈ 200-300 words (partner read-out)
            - long   ≈ 500-700 words (memo seed)
        """
        if length not in {"short", "medium", "long"}:
            length = "medium"
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        target_words = {"short": "60-90", "medium": "200-300", "long": "500-700"}[length]
        return (
            f"SUMMARY TASK — produce a {length} narrative summary "
            f"(~{target_words} words).\n\n"
            "Cover: what the company does, the problem, why now, the market, "
            "the model, traction, ask. End with a one-line investor angle "
            "(why this might or might not fit a generic thesis).\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def draft_investment_memo(
        bp_id: str,
        template: Optional[str] = None,
    ) -> str:
        """Pull the BP and request a one-page investment memo.

        Sections: Problem · Market · Team · Ask · Risks · Recommendation.
        `template` is reserved for P8 (template library); for P4 the agent
        writes the memo directly in markdown.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        return (
            "MEMO TASK — produce a one-page investment memo in markdown.\n\n"
            "Required sections (use H2 headers, in this order):\n"
            "  ## Snapshot          (1-2 sentence verdict + ask size)\n"
            "  ## Problem & Market\n"
            "  ## Solution & Moat\n"
            "  ## Team\n"
            "  ## Traction & Financials\n"
            "  ## Ask & Use of Funds\n"
            "  ## Risks\n"
            "  ## Recommendation\n\n"
            "Cite specific cards (e.g., 'per the Market card under "
            "Market Analysis tab') so the reasoning is auditable.\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def challenge_bp(bp_id: str) -> str:
        """Argue the bear case for this BP — adversarial review.

        Different from `audit_bp`: don't score, ARGUE. The output is a
        steelmanned counter-narrative you'd present in a partner meeting
        if you were the skeptic in the room. Find the strongest objection
        to each major claim, surface hidden assumptions, list risks the
        BP downplays, and identify the single most likely failure mode.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        return (
            "CHALLENGE TASK — produce the strongest bear case.\n\n"
            "You are a skeptical partner. Argue against this BP. Format:\n\n"
            "## Hidden assumptions\n"
            "  3-5 assumptions the BP treats as given but a critical reader would push on.\n"
            "  Cite the card the assumption sits in.\n\n"
            "## Counter-arguments\n"
            "  For each major claim (problem severity, market size, moat, traction,\n"
            "  team capability, ask sizing) write the strongest objection a skeptic\n"
            "  could mount — grounded in either the BP itself or known industry facts.\n\n"
            "## Most likely failure mode\n"
            "  ONE paragraph: how this company most likely fails. Specific, not generic.\n\n"
            "## Verdict\n"
            "  One line — what would have to be TRUE for the bear case to be wrong?\n\n"
            "Cite cards (e.g. 'the Market card claims X but ...') so it's auditable.\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def review_bp(bp_id: str) -> str:
        """Broader narrative review — flow, presentation, missing sections,
        internal contradictions, partner-readability.

        Different from `audit_bp` (which scores axes 0-10) and `challenge_bp`
        (which argues the bear case). `review_bp` reads the BP as a written
        document and reports on craft. Useful when an investor wants to know
        if a BP is *ready* to forward to colleagues, not whether it's a good
        deal.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        return (
            "REVIEW TASK — narrative critique of this BP as a written document.\n\n"
            "Cover:\n\n"
            "## Narrative flow\n"
            "  Does the story build? Is the problem set up before the solution?\n"
            "  Where does momentum drop?\n\n"
            "## Missing sections\n"
            "  What an investor would expect but doesn't find. Be specific:\n"
            "  'no churn cohort', 'no clear competitive matrix', etc.\n\n"
            "## Internal contradictions\n"
            "  Numbers or claims that don't agree across cards. Cite both sides.\n\n"
            "## Padding / weak content\n"
            "  Cards that are present but say nothing useful — name them.\n\n"
            "## Partner-readability\n"
            "  Could a partner skim this in 5 minutes and form a view? Why or why not?\n\n"
            "## Top-3 fix list\n"
            "  Concrete, actionable changes the founder should make BEFORE this\n"
            "  reaches another investor.\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def fact_check_bp(bp_id: str, claims_to_verify: Optional[list] = None) -> str:
        """Extract verifiable claims from this BP and prepare them for
        verification.

        The agent should THEN use `search_web` (and `read_file` against the
        Data Room if accessible) to verify each claim. Reports per claim:
        verified / disputed / unverifiable, with sources cited by URL.

        If `claims_to_verify` is provided, focus on those specific claims;
        otherwise extract candidates from the BP automatically.
        """
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            return "❌ Neo4j unavailable."
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return (
                f"❌ Business plan {bp_id} is not visible to you. "
                "Request a follow if it is followship-tier."
            )
        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return f"❌ Business plan {bp_id} not found."
        bp_payload = _bp_to_text(structure)
        focus = ""
        if claims_to_verify:
            focus = (
                "User-flagged claims to focus on:\n"
                + "\n".join(f"  - {c}" for c in claims_to_verify)
                + "\n\n"
            )
        return (
            "FACT-CHECK TASK — verify external claims in this BP.\n\n"
            + focus
            + "Steps:\n"
            "  1. Extract every VERIFIABLE external claim (market size, competitor\n"
            "     name + status, funding round of a named company, regulatory\n"
            "     fact, statistic). Skip purely internal claims like ARR — those\n"
            "     can't be web-verified.\n"
            "  2. For each claim, call `search_web` with a tight query.\n"
            "  3. Read the snippets and decide: verified · disputed · unverifiable.\n"
            "  4. Format the report as a markdown table:\n"
            "     | Claim | Source card | Status | Evidence (URL) |\n"
            "  5. End with a one-line takeaway: how reliable are this BP's external\n"
            "     claims overall?\n\n"
            "Rules:\n"
            "  - Always cite the URL when reporting evidence.\n"
            "  - If `search_web` returns budget-exhausted or not-configured,\n"
            "    surface that to the user — do NOT fabricate sources.\n"
            "  - 'unverifiable' is a valid answer; don't stretch.\n\n"
            "=== BP CONTENT ===\n" + bp_payload
        )

    @tool
    async def search_bps(query: str, top_k: int = 10) -> str:
        """Hybrid RAG search across the investor's visible BP universe.

        Pipeline: parse query into tag filters + residual → tag-filter Cypher
        → intersect with visibility → vector-search residual → group by BP →
        LLM rerank with one-sentence rationale per BP.

        Use when the investor asks open-ended discovery questions like
        'B2B SaaS in MENA with ARR > $500K targeting fintech'.
        """
        svc = get_rag_service()
        if not svc.is_available():
            return "❌ Neo4j unavailable."
        result = await svc.search(investor_id=investor_id, query=query, top_k=top_k)
        if not result["results"]:
            return (
                f"No matches in your visible universe for '{query}'.\n"
                f"Parsed filters: {json.dumps(result['parsed'], indent=2)}\n"
                f"Candidate count: {result['candidates_count']}"
            )
        compact = [
            {
                "bp_id": r["bp_id"],
                "title": r["title"],
                "entrepreneur": r["entrepreneur_name"],
                "company": r["company"],
                "match_card": f"{r['match_card_tab']} / {r['match_card_title']}",
                "match_score": r["match_score"],
                "rerank_score": r["rerank_score"],
                "rerank_rationale": r["rerank_rationale"],
            }
            for r in result["results"]
        ]
        return (
            f"RAG search ({len(compact)} hits) — parsed: {json.dumps(result['parsed'])}\n\n"
            + json.dumps(compact, indent=2)
        )

    @tool
    async def list_investor_templates() -> str:
        """List built-in transform templates (memo, scorecard) AND the
        investor's own uploaded templates from storage. Returns enough
        context (id, kind, label) for the user to pick which to use."""
        # Built-in
        builtins = await get_transform_service().list_templates()
        # Storage-uploaded templates (kind=template) + methodologies
        from app.services.investor_storage_service import (
            get_investor_storage_service,
        )
        storage = get_investor_storage_service()
        templates = await storage.list_files(investor_id, kind="template")
        methodologies = await storage.list_files(investor_id, kind="methodology")
        return (
            "Built-in templates:\n"
            + json.dumps(builtins, indent=2)
            + "\n\nMy uploaded templates ("
            + str(len(templates))
            + "):\n"
            + json.dumps(
                [
                    {"id": t["id"], "name": t["name"], "uploaded": t["created_at"]}
                    for t in templates
                ],
                indent=2,
            )
            + "\n\nMy methodologies ("
            + str(len(methodologies))
            + "):\n"
            + json.dumps(
                [
                    {"id": m["id"], "name": m["name"], "uploaded": m["created_at"]}
                    for m in methodologies
                ],
                indent=2,
            )
        )

    @tool
    async def transform_bp(
        bp_id: str,
        doc_ids: Optional[list] = None,
        template_id: Optional[str] = None,
        instructions: Optional[str] = None,
    ) -> str:
        """Transform an entrepreneur's BP into a target format.

        Two paths:
          - Pass `template_id` for a built-in template ('memo' or
            'scorecard'). Fast, deterministic, ships the same way as before.
          - Pass `doc_ids` (a list of file ids from the investor's storage)
            for a custom transform. The agent picks one file with kind=
            'template' and zero or more with kind='methodology'. The
            resulting filled file is saved to storage as kind='artefact'.

        Optional `instructions` is freeform user guidance ("use the strict
        policy", "skip risk section", etc.) the LLM applies to mapping.

        Visibility-gated. Returns a summary the user can act on.
        """
        # Path A: built-in template by id
        if template_id and not doc_ids:
            svc = get_transform_service()
            if not svc.is_available():
                return "❌ Neo4j unavailable."
            try:
                rec = await svc.transform(
                    investor_id=investor_id,
                    bp_id=bp_id,
                    template_id=template_id,
                )
            except ValueError as e:
                return f"❌ {e}"
            if rec is None:
                return (
                    f"❌ BP {bp_id} is not visible to you. "
                    "Use `request_follow` if it is followship-tier."
                )
            return (
                f"✅ Transform complete: '{rec.get('title')}' "
                f"(template={rec.get('template_label')}, "
                f"size={rec.get('size')} bytes). Artefact id: {rec.get('id')}. "
                "Tell the user it's available in their storage."
            )

        # Path B: custom storage-based transform
        if not doc_ids:
            return (
                "❌ Provide either `template_id` (built-in: 'memo' or "
                "'scorecard') or `doc_ids` (list of files from storage)."
            )

        from app.services.investor_storage_service import (
            get_investor_storage_service,
        )
        from app.skills.bp_to_custom_template_skill import (
            transform_bp_to_template,
        )
        storage = get_investor_storage_service()

        template_doc_id: Optional[str] = None
        methodology_ids: list = []
        unknown: list = []
        for did in doc_ids:
            meta = await storage.get_file(investor_id, did)
            if not meta:
                unknown.append(did)
                continue
            if meta.get("kind") == "template" and template_doc_id is None:
                template_doc_id = did
            elif meta.get("kind") == "methodology":
                methodology_ids.append(did)
            else:
                unknown.append(did)

        if not template_doc_id:
            return (
                "❌ At least one of the selected docs must be classified as "
                "kind='template'. Open Storage and reclassify if needed."
            )

        try:
            result = await transform_bp_to_template(
                investor_id=investor_id,
                bp_id=bp_id,
                template_file_id=template_doc_id,
                methodology_file_ids=methodology_ids,
                instructions=instructions or "",
            )
        except PermissionError:
            return "❌ This BP is not visible to you. Use `request_follow`."
        except FileNotFoundError as e:
            return f"❌ {e}"
        except ValueError as e:
            return f"❌ {e}"
        except Exception as e:
            return f"❌ Transform failed: {e}"

        gap_count = len(result.get("gaps", []))
        gap_examples = ", ".join(
            f"{g['sheet']}!{g['cell']} ({g['label']})"
            for g in (result.get("gaps") or [])[:3]
        )
        return (
            f"✅ Transform complete — saved as artefact: {result['artefact_filename']}\n"
            f"Filled {result['filled_count']}/{result['fields_total']} fields. "
            f"Gaps: {gap_count}"
            + (f" (e.g. {gap_examples})" if gap_examples else "")
            + ".\nThe user can download it from their Storage page."
        )


    @tool
    async def list_my_artefacts() -> str:
        """List artefacts the investor has produced via transforms."""
        rows = await get_transform_service().list_artefacts(investor_id)
        if not rows:
            return "You have no artefacts yet."
        compact = [
            {
                "id": r["id"],
                "title": r.get("title"),
                "template": r.get("template_label"),
                "bp": r.get("bp_title"),
                "created_at": r.get("created_at"),
            }
            for r in rows
        ]
        return f"My artefacts ({len(compact)}):\n" + json.dumps(compact, indent=2)

    # ── External web search (used for fact-checking investor-side claims) ──
    from app.skills.web_search_skill import (
        WebSearchError,
        search_web as _search_web_skill,
        search_competitors as _search_competitors_skill,
    )
    actor_key = f"inv:{investor_id}"

    @tool
    async def search_web(query: str, max_results: int = 5) -> str:
        """Search the public web. Returns up to `max_results` items with
        title, URL, and snippet.

        Use this when fact-checking entrepreneur claims (e.g. market size,
        competitor existence, funding history) or when the user asks
        about something that requires fresh information. ALWAYS cite the
        URL when reporting any fact from these results.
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
        """Find competitors for a company via composite web search. Useful
        for fact-checking the entrepreneur's "Competitive Landscape"
        section against reality."""
        try:
            hits = await _search_competitors_skill(
                actor_key, company_name, industry, region
            )
        except WebSearchError as e:
            return f"❌ {e}"
        if not hits:
            return f"No competitor results for {company_name!r}."
        out = [
            f"Competitor candidates for {company_name!r}:"
        ]
        for h in hits:
            out.append(f"\n• {h['title']}\n  {h['url']}\n  {h['snippet']}")
        return "\n".join(out)

    # When Kimi's native $web_search is enabled AND no Tavily key is
    # configured, suppress the Tavily-backed wrappers so the model
    # doesn't second-guess the native result and try them as fallbacks
    # (which would then fail). Mirrors the pattern in entrepreneur tools.
    from app.core.config import settings
    expose_tavily = bool(settings.tavily_api_key) or not settings.use_kimi_native_search

    out = [
        list_visible_bps,
        read_bp,
        request_follow,
        list_my_follows,
        audit_bp,
        challenge_bp,
        review_bp,
        fact_check_bp,
        summarize_bp,
        draft_investment_memo,
        search_bps,
        list_investor_templates,
        transform_bp,
        list_my_artefacts,
    ]
    if expose_tavily:
        out.extend([search_web, search_competitors])
    return out


# ─── helpers ─────────────────────────────────────────────────────────


def _bp_to_text(structure: dict) -> str:
    """Flatten the BP structure into a compact markdown block.

    Used as the canonical payload the agent reasons over for audit /
    summarize / draft_memo. Avoids json-blob overhead in the prompt.
    """
    lines: list[str] = []
    title = structure.get("title", "")
    company = structure.get("company") or "(unknown)"
    entrepreneur = structure.get("entrepreneur_name") or "(unknown)"
    lines.append(f"# {title}")
    lines.append(f"_Entrepreneur: {entrepreneur} · Company: {company}_\n")
    for tab in structure.get("tabs", []):
        lines.append(f"\n## {tab.get('name', '(untitled tab)')}")
        cards = tab.get("cards", [])
        if not cards:
            lines.append("_(no cards)_")
            continue
        for card in cards:
            lines.append(f"\n### {card.get('title', '(untitled card)')}")
            content = (card.get("content_md") or "").strip()
            if content:
                lines.append(content)
            else:
                lines.append("_(empty)_")
    return "\n".join(lines)
