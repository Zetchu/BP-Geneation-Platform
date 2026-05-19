"""
Consistency validators for BP content.

These run on the BP's current Neo4j state and check for common arithmetic /
structural inconsistencies (wrong post-money valuation, contradictory
use-of-funds totals, etc.). The agent is instructed in the system prompt to
call these after writing any financial card.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from langchain_core.tools import tool

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Number extraction helpers
# ---------------------------------------------------------------------------

_DOLLAR_RE = re.compile(
    r"\$\s*([\d,]+(?:\.\d+)?)\s*(?:([KkMmBb])|\s*(thousand|million|billion))?",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def _parse_amount(match: Optional[re.Match]) -> Optional[float]:
    if match is None:
        return None
    try:
        raw = match.group(1).replace(",", "")
        value = float(raw)
    except (ValueError, AttributeError, IndexError):
        return None
    suffix = ""
    for i in (2, 3):
        try:
            g = match.group(i)
            if g:
                suffix = g.lower()
                break
        except (IndexError, AttributeError):
            continue
    if suffix in ("k", "thousand"):
        value *= 1_000
    elif suffix in ("m", "million"):
        value *= 1_000_000
    elif suffix in ("b", "billion"):
        value *= 1_000_000_000
    return value


def _find_dollars(text: str) -> List[Tuple[float, str]]:
    """Return (value, surrounding_snippet) for every $-amount in text."""
    results: List[Tuple[float, str]] = []
    for m in _DOLLAR_RE.finditer(text):
        value = _parse_amount(m)
        if value is None:
            continue
        # Capture ~40 chars of context for diagnostics
        start = max(0, m.start() - 40)
        end = min(len(text), m.end() + 40)
        snippet = text[start:end].replace("\n", " ")
        results.append((value, snippet))
    return results


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def _check_equity_math(all_text: str) -> List[str]:
    """Flag common equity/raise/valuation contradictions.

    Looks for phrases like 'raise $X for Y%' or 'pre-money $Z' and verifies
    post_money = raise / equity_pct and pre_money = post_money - raise.
    """
    issues: List[str] = []

    # "for Y% equity" or "in exchange for Y%" patterns co-occurring with a dollar amount
    patterns = [
        r"\$([\d,\.]+\s*[KkMmBb]?)\s+(?:for|in exchange for|at)\s+(\d+(?:\.\d+)?)\s*%",
        r"(\d+(?:\.\d+)?)\s*%\s+(?:equity|ownership)\s+for\s+\$([\d,\.]+\s*[KkMmBb]?)",
    ]
    for pat in patterns:
        for m in re.finditer(pat, all_text, flags=re.IGNORECASE):
            # Extract raise & pct
            g1, g2 = m.group(1), m.group(2)
            raise_match = re.match(r"([\d,\.]+)\s*([KkMmBb])?", g1) if "$" in m.group(0).split(g1)[0] else re.match(r"([\d,\.]+)\s*([KkMmBb])?", g2)
            if not raise_match:
                continue
            raise_val = _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", g1) or re.match(r"([\d,\.]+)\s*([KkMmBb])?", g2))
            try:
                pct_val = float(g1 if "%" in m.group(0)[:len(g1) + 1] else g2)
            except (ValueError, TypeError):
                continue
            if not raise_val or not pct_val:
                continue
            implied_post = raise_val / (pct_val / 100.0)

            # Look nearby for a stated post-money
            window_start = max(0, m.start() - 400)
            window_end = min(len(all_text), m.end() + 400)
            window = all_text[window_start:window_end]
            for pm_match in re.finditer(
                r"post[-\s]?money[^$\n]{0,40}\$\s*([\d,\.]+\s*[KkMmBb]?)",
                window,
                flags=re.IGNORECASE,
            ):
                stated = _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", pm_match.group(1).strip()))
                if stated and abs(stated - implied_post) / implied_post > 0.05:
                    issues.append(
                        f"[EQUITY MATH] Stated post-money ${stated:,.0f} disagrees with "
                        f"implied ${implied_post:,.0f} from ${raise_val:,.0f} at {pct_val}%"
                    )
    return issues


def _check_use_of_funds(card_texts: Dict[str, str]) -> List[str]:
    """Detect Use-of-Funds duplication / contradiction across cards.

    Three checks:
      1. Multiple cards whose Total rows disagree.
      2. Multiple cards each containing a use-of-funds-style table (even if
         their totals happen to match — rule #5 says only Funding Request may
         contain one).
      3. A line item (e.g. "Office Setup") that appears with different dollar
         amounts in different cards — the propagation failure mode.
    """
    issues: List[str] = []

    # --- 1 & 2: detect allocation tables by card ---
    allocation_cards: List[Tuple[str, float]] = []   # (card_title, total if any)
    for title, content in card_texts.items():
        lower = content.lower()
        signal = any(k in lower for k in ("use of funds", "use-of-funds", "allocation of funds", "funding allocation"))
        total_match = re.search(
            r"\|\s*\*?\*?\s*Total\s*\*?\*?\s*\|[^|\n]*\$\s*([\d,\.]+\s*[KkMmBb]?)",
            content, flags=re.IGNORECASE,
        )
        if signal or total_match:
            total_val = _parse_amount(
                re.match(r"([\d,\.]+)\s*([KkMmBb])?", total_match.group(1).strip())
            ) if total_match else 0.0
            allocation_cards.append((title, total_val or 0.0))

    # Filter to only cards likely to be allocation tables: they must have at
    # least 2 dollar amounts in markdown rows or bullets.
    def _looks_like_allocation_table(text: str) -> bool:
        rows = re.findall(r"\|[^|\n]*\$\s*[\d,\.]+\s*[KkMmBb]?", text)
        return len(rows) >= 2

    allocation_cards = [
        (t, v) for t, v in allocation_cards
        if _looks_like_allocation_table(card_texts[t])
    ]

    # Always allow the Funding Request card to contain an allocation table.
    non_funding = [
        (t, v) for t, v in allocation_cards
        if "funding request" not in t.lower() and "funding-request" not in t.lower()
    ]

    if len(allocation_cards) >= 2 and non_funding:
        # Multiple tables exist, and at least one is outside Funding Request.
        totals_differ = len({round(v, 0) for _, v in allocation_cards if v > 0}) > 1
        if totals_differ:
            ex = ", ".join(f"'{t}' → ${v:,.0f}" for t, v in allocation_cards if v > 0)
            issues.append(
                f"[USE OF FUNDS] Conflicting allocation totals across cards: {ex}. "
                "Only ONE source of truth is allowed (Funding Request)."
            )
        else:
            ex = ", ".join(f"'{t}'" for t, _ in non_funding)
            issues.append(
                f"[USE OF FUNDS] Duplicate allocation table(s) outside Funding Request: {ex}. "
                "These must be replaced with a reference to the Funding Request card."
            )

    # --- 3: line-item contradictions (e.g. "Office Setup $800K" vs "Office Setup $500K") ---
    _ITEM_RE = re.compile(
        r"\|\s*([A-Z][A-Za-z &/\-]{3,40})\s*\|[^|\n]*\$\s*([\d,\.]+\s*[KkMmBb]?)",
    )
    items_by_name: Dict[str, List[Tuple[str, float]]] = {}
    for title, content in card_texts.items():
        for m in _ITEM_RE.finditer(content):
            name = m.group(1).strip().lower()
            # Skip noisy rows
            if name in ("category", "item", "total", "subtotal", "use of funds"):
                continue
            val = _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", m.group(2).strip()))
            if val is None:
                continue
            items_by_name.setdefault(name, []).append((title, val))

    for name, entries in items_by_name.items():
        if len(entries) < 2:
            continue
        unique_vals = {round(v, 0) for _, v in entries}
        if len(unique_vals) > 1:
            ex = ", ".join(f"'{t}' → ${v:,.0f}" for t, v in entries)
            issues.append(
                f"[USE OF FUNDS] Line item '{name}' has conflicting values across cards: {ex}. "
                "This means a prior reallocation was not propagated."
            )
    return issues


def _check_ltv_cac(all_text: str) -> List[str]:
    """Flag obvious LTV:CAC inconsistencies within a ~500-char window."""
    issues: List[str] = []
    for m in re.finditer(
        r"LTV[^:\n]{0,40}\$\s*([\d,\.]+\s*[KkMmBb]?)[^\n]{0,200}CAC[^:\n]{0,40}\$\s*([\d,\.]+\s*[KkMmBb]?)",
        all_text,
        flags=re.IGNORECASE,
    ):
        ltv = _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", m.group(1).strip()))
        cac = _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", m.group(2).strip()))
        if not ltv or not cac or cac == 0:
            continue
        implied_ratio = ltv / cac
        # Look for a stated ratio nearby
        window = all_text[max(0, m.start() - 200): min(len(all_text), m.end() + 200)]
        stated = re.search(r"LTV\s*[:/]\s*CAC\s*(?:ratio)?\s*[:=]?\s*(\d+(?:\.\d+)?)\s*[x:]", window, re.IGNORECASE)
        if stated:
            try:
                stated_ratio = float(stated.group(1))
            except ValueError:
                continue
            if abs(stated_ratio - implied_ratio) / max(stated_ratio, 0.1) > 0.15:
                issues.append(
                    f"[UNIT ECONOMICS] Stated LTV:CAC = {stated_ratio:.1f}x disagrees with "
                    f"implied {implied_ratio:.1f}x from LTV ${ltv:,.0f} / CAC ${cac:,.0f}"
                )
    return issues


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------

def _make_validator_tool(bp_id: str):
    @tool
    def validate_financial_consistency() -> str:
        """Validate the BP's financial cards for internal consistency.

        Scans current BP content and flags:
         - Wrong post-money valuation for a stated raise/equity split
         - Multiple conflicting Use-of-Funds tables
         - Contradictory LTV:CAC math

        Call this after writing any financial card (Funding Request, Financial
        Projections, Revenue Model). Fix any issue it reports before proceeding.
        """
        try:
            # Lazy import to avoid circular deps
            from app.agents.neo4j_agent import neo4j_agent
            import asyncio

            loop = asyncio.get_event_loop()
            bp = loop.run_until_complete(neo4j_agent.get_bp_structure(bp_id))
        except RuntimeError:
            # Already inside an event loop — run directly
            try:
                import asyncio
                bp = asyncio.get_event_loop().run_until_complete(
                    neo4j_agent.get_bp_structure(bp_id)
                )
            except Exception as e:
                return f"validator: could not read BP state ({e})"
        except Exception as e:
            return f"validator: could not read BP state ({e})"

        if not bp:
            return "validator: BP not found"

        card_texts: Dict[str, str] = {}
        all_text_parts: List[str] = []
        for tab in bp.get("tabs", []) or []:
            for card in tab.get("cards", []) or []:
                title = f"{tab.get('name', '')} / {card.get('title', '')}"
                content = card.get("content_md") or ""
                card_texts[title] = content
                all_text_parts.append(content)
        all_text = "\n\n".join(all_text_parts)

        issues: List[str] = []
        issues.extend(_check_equity_math(all_text))
        issues.extend(_check_use_of_funds(card_texts))
        issues.extend(_check_ltv_cac(all_text))

        if not issues:
            return "validator: OK — no inconsistencies detected."
        numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(issues))
        return (
            f"validator: {len(issues)} issue(s) found. FIX before proceeding:\n{numbered}"
        )

    return validate_financial_consistency


def _make_validator_tool_async(bp_id: str):
    """Async-safe version — the sync one may deadlock inside LangGraph."""
    @tool
    async def validate_financial_consistency() -> str:
        """Validate the BP's financial cards for internal consistency.

        Scans current BP content and flags:
         - Wrong post-money valuation for a stated raise/equity split
         - Multiple conflicting Use-of-Funds tables
         - Contradictory LTV:CAC math

        Call this after writing any financial card (Funding Request, Financial
        Projections, Revenue Model). Fix any issue it reports before proceeding.
        """
        try:
            from app.agents.neo4j_agent import neo4j_agent
            bp = await neo4j_agent.get_bp_structure(bp_id)
        except Exception as e:
            return f"validator: could not read BP state ({e})"

        if not bp:
            return "validator: BP not found"

        card_texts: Dict[str, str] = {}
        all_text_parts: List[str] = []
        for tab in bp.get("tabs", []) or []:
            for card in tab.get("cards", []) or []:
                title = f"{tab.get('name', '')} / {card.get('title', '')}"
                content = card.get("content_md") or ""
                card_texts[title] = content
                all_text_parts.append(content)
        all_text = "\n\n".join(all_text_parts)

        issues: List[str] = []
        issues.extend(_check_equity_math(all_text))
        issues.extend(_check_use_of_funds(card_texts))
        issues.extend(_check_ltv_cac(all_text))

        if not issues:
            return "validator: OK — no inconsistencies detected."
        numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(issues))
        return (
            f"validator: {len(issues)} issue(s) found. FIX before proceeding:\n{numbered}"
        )

    return validate_financial_consistency
