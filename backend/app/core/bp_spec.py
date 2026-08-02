"""
Canonical Business-Plan specification — the single source of truth for the
sections an investor-ready BP must contain.

Consolidates what used to be three drifting definitions:
  * the 8 narrative tabs created on every BP (entrepreneur_service.DEFAULT_TABS)
  * the finer-grained Excel sheets (bp_templates.EXPECTED_SHEETS)
  * the doc-extraction section headers (doc_extraction_skill.SECTION_HEADERS)

`entrepreneur_service.DEFAULT_TABS` now derives from `default_tabs()` here, so
the section set has one edit point. The readiness engine
(`services/readiness_service.py`) scores a BP against this spec to tell the
entrepreneur, section by section, what is missing to pitch investors / banks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class BPSection:
    slug: str
    name: str
    order: int
    icon: str
    # Relative importance in the overall readiness score (higher = more weight).
    weight: float
    category: str            # narrative | market | model | team | financial
    # A strong section is at least this many words.
    solid_words: int
    # True for data-heavy sections that should contain concrete numbers.
    data_backed: bool
    # One-line, entrepreneur-facing nudge shown when the section is missing/thin.
    missing_prompt: str
    # Concrete signals a reviewer looks for (surfaced as "what's missing" hints).
    signals: List[str] = field(default_factory=list)


BP_SPEC: List[BPSection] = [
    BPSection(
        slug="executive-summary", name="Executive Summary", order=0, icon="FileText",
        weight=1.2, category="narrative", solid_words=180, data_backed=False,
        missing_prompt=(
            "Write a one-paragraph summary an investor can grasp in 30 seconds: "
            "what you do, for whom, your traction, and the ask."
        ),
        signals=["one-line pitch", "traction proof point", "the raise / ask"],
    ),
    BPSection(
        slug="problem-solution", name="Problem & Solution", order=1, icon="Lightbulb",
        weight=1.0, category="narrative", solid_words=200, data_backed=False,
        missing_prompt=(
            "Describe the specific, painful problem and how your solution uniquely "
            "solves it — and why now."
        ),
        signals=["quantified pain", "why now", "why you"],
    ),
    BPSection(
        slug="market-analysis", name="Market Analysis", order=2, icon="TrendingUp",
        weight=1.1, category="market", solid_words=220, data_backed=True,
        missing_prompt=(
            "Size the market (TAM/SAM/SOM) with sourced numbers and name the real "
            "competitors."
        ),
        signals=["TAM/SAM/SOM with a source", "named competitors", "growth rate"],
    ),
    BPSection(
        slug="business-model", name="Business Model", order=3, icon="Briefcase",
        weight=1.1, category="model", solid_words=200, data_backed=True,
        missing_prompt=(
            "Explain exactly how you make money: pricing, unit economics, and margins."
        ),
        signals=["pricing", "unit economics (LTV/CAC)", "gross margin"],
    ),
    BPSection(
        slug="go-to-market", name="Go-to-Market", order=4, icon="Rocket",
        weight=0.9, category="model", solid_words=180, data_backed=False,
        missing_prompt=(
            "Lay out how you acquire customers: channels, CAC, and the first "
            "12-month motion."
        ),
        signals=["acquisition channels", "CAC", "sales motion"],
    ),
    BPSection(
        slug="team", name="Team", order=5, icon="Users",
        weight=0.9, category="team", solid_words=120, data_backed=False,
        missing_prompt=(
            "Introduce the founders and why this team is uniquely able to win — "
            "and name the key hires still to make."
        ),
        signals=["founder backgrounds", "relevant domain proof", "key hiring gaps"],
    ),
    BPSection(
        slug="financials", name="Financials", order=6, icon="DollarSign",
        weight=1.3, category="financial", solid_words=180, data_backed=True,
        missing_prompt=(
            "Provide a 3-year projection with revenue, costs, and the key "
            "assumptions behind them."
        ),
        signals=["3-year revenue", "cost structure", "stated assumptions", "path to profitability"],
    ),
    BPSection(
        slug="funding-request", name="Funding Request", order=7, icon="Target",
        weight=1.2, category="financial", solid_words=120, data_backed=True,
        missing_prompt=(
            "State the raise amount, the use of funds, and the milestones it unlocks."
        ),
        signals=["raise amount", "use of funds", "runway", "milestones"],
    ),
]

SECTION_SLUGS: List[str] = [s.slug for s in BP_SPEC]
_BY_SLUG = {s.slug: s for s in BP_SPEC}


def section_for(slug: str) -> Optional[BPSection]:
    return _BY_SLUG.get(slug)


def default_tabs() -> List[dict]:
    """The tab seed structure used when creating a new BP.

    `entrepreneur_service.DEFAULT_TABS` derives from this so there is a single
    source of truth for the canonical section set.
    """
    return [
        {"name": s.name, "slug": s.slug, "order_index": s.order, "icon": s.icon}
        for s in BP_SPEC
    ]
