"""
Web search skill — Tavily-backed.

Why Tavily: built for agents (clean snippets ready to cite, no Google ToS
issues, fast). Our Deep Agent runs through LangChain's OpenAI-compatible
adapter, so Kimi's native `$web_search` builtin is unreachable from the
agent — we need an external wrapper.

Two tool surfaces:
  - search_web(query, max_results) → generic
  - search_competitors(company, industry, region?) → composite, runs
    targeted queries + dedups by URL

Behavior contract:
  - Missing TAVILY_API_KEY → returns "❌ Web search is not configured"
    so the agent surfaces the gap rather than fabricating.
  - Daily budget exhausted → returns "❌ Search budget exhausted today"
    so the agent falls back to the Data Room.
  - Every result includes `url` + `title` + `snippet`; the agent's system
    prompt must require URL citation for any external claim.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import settings
from app.services.search_budget_service import get_search_budget_service

logger = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"


class WebSearchError(Exception):
    """Surfaced upward to the tool wrapper as a clean error string."""


async def search_web(
    actor_key: str,
    query: str,
    max_results: int = 5,
) -> List[Dict[str, Any]]:
    """Basic Tavily search. Caller passes `actor_key` for budget tracking.

    Raises `WebSearchError` with a user-facing reason on every failure mode
    (no key, budget exhausted, network, malformed response) so the agent
    tool wrapper can report it.
    """
    api_key = settings.tavily_api_key
    if not api_key:
        raise WebSearchError(
            "Web search is not configured (TAVILY_API_KEY missing). "
            "Use the Data Room or ask the user."
        )
    if not query or not query.strip():
        raise WebSearchError("Empty query.")

    # Budget gate
    allowed, used, limit = await get_search_budget_service().check_and_increment(
        actor_key=actor_key, kind="web"
    )
    if not allowed:
        raise WebSearchError(
            f"Search budget exhausted today ({used}/{limit} web searches). "
            "Try tomorrow or use the Data Room."
        )

    payload = {
        "api_key": api_key,
        "query": query[:300],  # cap query length
        "search_depth": "basic",
        "max_results": max(1, min(max_results, 10)),
        "include_answer": False,
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.post(TAVILY_URL, json=payload)
        if r.status_code != 200:
            raise WebSearchError(
                f"Tavily returned {r.status_code}: {r.text[:200]}"
            )
        body = r.json()
    except httpx.HTTPError as e:
        raise WebSearchError(f"Web search network error: {e}") from e
    except ValueError as e:
        raise WebSearchError(f"Web search parse error: {e}") from e

    results = []
    for item in (body.get("results") or [])[:max_results]:
        results.append(
            {
                "title": item.get("title", "")[:200],
                "url": item.get("url", ""),
                "snippet": (item.get("content") or "")[:600],
                "score": float(item.get("score") or 0.0),
            }
        )
    return results


async def search_competitors(
    actor_key: str,
    company_name: str,
    industry: Optional[str] = None,
    region: Optional[str] = None,
    max_results: int = 8,
) -> List[Dict[str, Any]]:
    """Composite competitor search — 2-3 targeted Tavily queries + dedup."""
    if not company_name or not company_name.strip():
        raise WebSearchError("Empty company name.")

    queries = [f"{company_name} competitors"]
    if industry:
        queries.append(f"{industry} startups{f' in {region}' if region else ''}")
    queries.append(f"{company_name} alternatives")

    seen: Dict[str, Dict[str, Any]] = {}
    last_error: Optional[Exception] = None
    for q in queries:
        try:
            hits = await search_web(actor_key=actor_key, query=q, max_results=5)
        except WebSearchError as e:
            # If budget runs out mid-batch, surface partial results below.
            last_error = e
            break
        for h in hits:
            url = h.get("url", "")
            if not url or url in seen:
                continue
            seen[url] = h

    out = list(seen.values())[:max_results]
    if not out and last_error is not None:
        raise last_error
    return out
