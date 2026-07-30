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

    # "for Y% equity" or "in exchange for Y%" patterns co-occurring with a
    # dollar amount. Group roles are explicit per pattern — pattern 1 captures
    # (raise, pct), pattern 2 captures (pct, raise). A previous heuristic that
    # re-derived the raise from "whichever group parses first" silently used
    # the PERCENTAGE as the raise for pattern 2, flagging correct BPs.
    patterns = [
        (r"\$([\d,\.]+\s*[KkMmBb]?)\s+(?:for|in exchange for|at)\s+(\d+(?:\.\d+)?)\s*%", 1, 2),
        (r"(\d+(?:\.\d+)?)\s*%\s+(?:equity|ownership)\s+for\s+\$([\d,\.]+\s*[KkMmBb]?)", 2, 1),
    ]
    for pat, raise_g, pct_g in patterns:
        for m in re.finditer(pat, all_text, flags=re.IGNORECASE):
            raise_val = _parse_amount(
                re.match(r"([\d,\.]+)\s*([KkMmBb])?", m.group(raise_g).strip())
            )
            try:
                pct_val = float(m.group(pct_g))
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


# Keywords that introduce a Use-of-Funds / allocation table.
_UOF_KEYWORDS = ("use of funds", "use-of-funds", "allocation of funds", "funding allocation")

_TOTAL_ROW_RE = re.compile(
    r"\|\s*\*?\*?\s*Total\s*\*?\*?\s*\|[^|\n]*\$\s*[\d,\.]+", re.IGNORECASE
)


def _total_row_regions(content: str) -> str:
    """Return markdown tables that end in a '| Total | $X |' row.

    A duplicated allocation table pasted under a non-UoF heading ('## Capital
    Deployment') has no keyword for `_allocation_region` to anchor on, but it
    still carries a Total row. These tables feed ONLY the line-item
    contradiction check — never the duplicate-table check — because revenue /
    cost projection tables legitimately end in Total rows too.
    """
    regions: List[str] = []
    lines = content.splitlines()
    block: List[str] = []

    def _flush() -> None:
        if not block:
            return
        text = "\n".join(block)
        dollar_rows = sum(1 for b in block if re.search(r"\$\s*[\d,\.]+", b))
        # Total row + at least 2 dollar line items.
        if _TOTAL_ROW_RE.search(text) and dollar_rows >= 3:
            regions.append(text)
        block.clear()

    for ln in lines:
        if ln.strip().startswith("|"):
            block.append(ln)
        else:
            _flush()
    _flush()
    return "\n\n".join(regions)


def _allocation_region(content: str) -> str:
    """Return the text of any *real* use-of-funds allocation table(s) in a card.

    A card only counts as containing an allocation table when a markdown table
    with >=2 dollar rows appears IMMEDIATELY under a use-of-funds keyword or
    heading. A cross-reference sentence ("See the Funding Request for the use of
    funds") has the keyword but no adjacent table, and a table sitting under a
    *different* heading (e.g. "## Pricing & ACV Assumptions") belongs to that
    section — both are excluded. This stops pricing / unit-economics tables from
    being mistaken for fund allocations (the false-positive that pinned every
    plan at "needs fixes").
    """
    lines = content.splitlines()
    n = len(lines)
    regions: List[str] = []
    for i, ln in enumerate(lines):
        if not any(k in ln.lower() for k in _UOF_KEYWORDS):
            continue
        # Walk forward to the table the keyword introduces, skipping blank lines
        # and headings that themselves mention use-of-funds. A short intro
        # sentence between the heading and the table is normal LLM card output
        # ("We will deploy the $2M raise as follows:") — tolerate a few prose
        # lines, but stop at a foreign heading (that's a different section).
        table_start: Optional[int] = None
        probe = i + 1
        prose_seen = 0
        while probe < n:
            s = lines[probe].strip()
            if s == "":
                probe += 1
                continue
            if s.startswith("|"):
                table_start = probe
                break
            if s.startswith("#"):
                if any(k in s.lower() for k in _UOF_KEYWORDS):
                    probe += 1
                    continue
                # Foreign heading → the keyword's section ended without a table.
                break
            prose_seen += 1
            if prose_seen > 3:
                # Too much prose — the keyword was a mention, not a table header.
                break
            probe += 1
        if table_start is None:
            continue
        block: List[str] = []
        k = table_start
        while k < n and lines[k].strip().startswith("|"):
            block.append(lines[k])
            k += 1
        if sum(1 for b in block if re.search(r"\$\s*[\d,\.]+", b)) >= 2:
            regions.append("\n".join(block))
    return "\n\n".join(regions)


def _check_use_of_funds(card_texts: Dict[str, str]) -> List[str]:
    """Detect Use-of-Funds duplication / contradiction across cards.

    Only *real* allocation tables count — a table with >=2 dollar rows placed
    directly under a use-of-funds keyword/heading (see `_allocation_region`).
    Cross-references and pricing / unit-economics tables are ignored so they
    never masquerade as fund allocations.

    Three checks:
      1. Multiple allocation tables whose Total rows disagree.
      2. More than one allocation table at all (rule #5: only Funding Request
         may contain one).
      3. A line item that appears with different dollar amounts across
         allocation tables — the propagation failure mode.
    """
    issues: List[str] = []

    # Extract the genuine allocation-table region(s) from each card.
    regions: Dict[str, str] = {}
    for title, content in card_texts.items():
        region = _allocation_region(content)
        if region:
            regions[title] = region

    def _region_total(region: str) -> float:
        m = re.search(
            r"\|\s*\*?\*?\s*Total\s*\*?\*?\s*\|[^|\n]*\$\s*([\d,\.]+\s*[KkMmBb]?)",
            region, flags=re.IGNORECASE,
        )
        if not m:
            return 0.0
        return _parse_amount(re.match(r"([\d,\.]+)\s*([KkMmBb])?", m.group(1).strip())) or 0.0

    allocation_cards: List[Tuple[str, float]] = [(t, _region_total(r)) for t, r in regions.items()]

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

    # --- 3: line-item contradictions (e.g. "Office Setup $800K" vs "Office Setup
    # $500K") — compared ONLY within genuine allocation tables, so pricing tiers
    # and unit-economics rows can't be mistaken for reallocated fund line items.
    # Keyword-less tables with a Total row also participate here (and only
    # here), so a duplicated allocation table under a different heading can't
    # escape propagation checks.
    item_regions: Dict[str, str] = dict(regions)
    for title, content in card_texts.items():
        extra = _total_row_regions(content)
        if extra:
            merged = (item_regions.get(title, "") + "\n\n" + extra).strip()
            item_regions[title] = merged

    _ITEM_RE = re.compile(
        r"\|\s*([A-Z][A-Za-z &/\-]{3,40})\s*\|[^|\n]*\$\s*([\d,\.]+\s*[KkMmBb]?)",
    )
    items_by_name: Dict[str, List[Tuple[str, float]]] = {}
    for title, region in item_regions.items():
        for m in _ITEM_RE.finditer(region):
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
