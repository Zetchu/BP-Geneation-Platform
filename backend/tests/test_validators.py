"""
Tests for the financial-consistency validators, focused on the use-of-funds
checks — specifically the false positive where SaaS pricing tiers and
unit-economics tables were mistaken for fund allocations (which pinned every
plan at "needs fixes").

Run from the backend dir:  ``python -m pytest tests/test_validators.py``
"""

from app.deepagents.validators import (
    _allocation_region,
    _check_equity_math,
    _check_use_of_funds,
)


# A real Revenue Model card: pricing tiers + unit economics, NO use-of-funds.
REVENUE = """## Pricing Tiers

| Tier | ARPA |
| --- | --- |
| Starter | $6,000 |
| Growth | $24,000 |
| Enterprise | $100,000 |

## Unit Economics

| Tier | CAC | LTV |
| --- | --- | --- |
| Starter | $2,000 | $18,000 |
| Growth | $8,000 | $150,000 |
| Enterprise | $25,000 | $1,500,000 |
"""

# Key Assumptions: a cross-reference to Funding Request + more pricing rows.
KEY_ASSUMPTIONS = """See the **Funding Request** section for the detailed use-of-funds breakdown.

## Pricing & ACV Assumptions

| Tier | Price |
| --- | --- |
| Starter | $6,000/year |
| Growth | $24,000/year |
"""

# A genuine allocation table under a use-of-funds heading.
FUNDING = """## Use of Funds

| Category | Amount |
| --- | --- |
| Engineering | $1,500,000 |
| Sales & Marketing | $750,000 |
| Total | $3,000,000 |
"""


def test_pricing_and_reference_do_not_false_positive():
    """The exact regression: pricing tiers + a 'see Funding Request' pointer must
    NOT be reported as use-of-funds contradictions."""
    issues = _check_use_of_funds(
        {
            "Business Model / Revenue Model": REVENUE,
            "Financials / Key Assumptions": KEY_ASSUMPTIONS,
        }
    )
    assert issues == [], issues


def test_single_real_allocation_table_is_clean():
    """One genuine allocation table (in Funding Request) alongside pricing cards
    is fine — nothing to flag."""
    issues = _check_use_of_funds(
        {
            "Funding Request / Funding Request": FUNDING,
            "Business Model / Revenue Model": REVENUE,
        }
    )
    assert issues == [], issues


def test_allocation_region_ignores_reference_sentence():
    assert _allocation_region(KEY_ASSUMPTIONS) == ""
    assert _allocation_region(REVENUE) == ""


def test_allocation_region_extracts_real_table():
    region = _allocation_region(FUNDING)
    assert "Engineering" in region
    assert "Total" in region


def test_duplicate_allocation_table_still_flagged():
    """A real duplicate allocation table outside Funding Request must still be
    caught — the fix must not blind the validator to genuine problems."""
    dup = """## Use of Funds

| Category | Amount |
| --- | --- |
| Engineering | $900,000 |
| Sales & Marketing | $600,000 |
| Total | $2,000,000 |
"""
    issues = _check_use_of_funds(
        {
            "Funding Request / Funding Request": FUNDING,
            "Executive Summary / Company Overview": dup,
        }
    )
    assert any("USE OF FUNDS" in i for i in issues), issues
    # $3M vs $2M totals disagree.
    assert any("Conflicting allocation totals" in i for i in issues), issues


def test_allocation_region_tolerates_intro_prose():
    """Standard LLM card shape: heading + one intro sentence + the table. The
    region walker must not give up on the prose line (false-negative regression
    caught by adversarial review)."""
    card = """## Use of Funds

We will deploy the $2M raise as follows:

| Category | Amount |
| --- | --- |
| Engineering | $1,200,000 |
| Sales | $800,000 |
| Total | $2,000,000 |
"""
    region = _allocation_region(card)
    assert "Engineering" in region and "Total" in region


def test_allocation_region_gives_up_after_long_prose():
    """A keyword followed by paragraphs of prose (no adjacent table) is a
    mention, not a table header — even if an unrelated table appears later."""
    card = """Our use of funds is described below.

Paragraph one about strategy.
Paragraph two about hiring.
Paragraph three about milestones.
Paragraph four about runway.

| Tier | Price |
| --- | --- |
| Starter | $6,000 |
| Growth | $24,000 |
"""
    assert _allocation_region(card) == ""


def test_keywordless_duplicate_table_line_items_still_checked():
    """A duplicated allocation table pasted under a NON-UoF heading ('Capital
    Deployment') has no keyword, but its Total row marks it as allocation-like
    — conflicting line items vs the real Funding Request table must be caught
    (escape found by adversarial review of the region-scoping fix)."""
    dup_no_keyword = """## Capital Deployment

| Item | Amount |
| --- | --- |
| Engineering | $900,000 |
| Sales & Marketing | $750,000 |
| Total | $1,650,000 |
"""
    issues = _check_use_of_funds(
        {
            "Funding Request / Funding Request": FUNDING,
            "Financials / Projections": dup_no_keyword,
        }
    )
    # Engineering $1.5M (FR) vs $900K (dup) — propagation failure flagged.
    assert any("engineering" in i.lower() for i in issues), issues


def test_projection_table_with_total_not_flagged_as_duplicate():
    """A revenue-projection table ending in a Total row must NOT trigger the
    duplicate-allocation-table check — only line-item contradictions count for
    keyword-less tables."""
    projections = """## Revenue Projections

| Year | Revenue |
| --- | --- |
| Year 1 | $500,000 |
| Year 2 | $1,200,000 |
| Total | $1,700,000 |
"""
    issues = _check_use_of_funds(
        {
            "Funding Request / Funding Request": FUNDING,
            "Financials / Projections": projections,
        }
    )
    assert issues == [], issues


# ── equity math ──────────────────────────────────────────────────────────

def test_equity_math_pct_first_phrasing_no_false_positive():
    """'20% equity for $2,000,000' with a CORRECT post-money must not be
    flagged. The old code used the percentage as the raise amount (implied
    post-money $100) and flagged every correct BP using this phrasing."""
    text = (
        "We are offering 20% equity for $2,000,000, implying a "
        "post-money valuation of $10,000,000."
    )
    assert _check_equity_math(text) == []


def test_equity_math_pct_first_phrasing_true_positive():
    """The same phrasing with a WRONG post-money must still be flagged, with
    the correct implied value in the message."""
    text = (
        "We are offering 20% equity for $2,000,000, implying a "
        "post-money valuation of $25,000,000."
    )
    issues = _check_equity_math(text)
    assert len(issues) == 1
    assert "$10,000,000" in issues[0]  # correct implied post-money


def test_equity_math_dollar_first_phrasing_still_works():
    """'$2M for 20%' (pattern 1) — wrong stated post-money is flagged."""
    text = "Raising $2,000,000 for 20% equity at a post-money of $25,000,000."
    issues = _check_equity_math(text)
    assert len(issues) == 1
    assert "$10,000,000" in issues[0]


def test_line_item_conflict_across_allocation_tables_flagged():
    """The same line item with different amounts across two allocation tables is
    still a real propagation failure."""
    other = """## Use of Funds

| Category | Amount |
| --- | --- |
| Engineering | $900,000 |
| Sales & Marketing | $750,000 |
"""
    issues = _check_use_of_funds(
        {
            "Funding Request / Funding Request": FUNDING,
            "Financials / Allocation": other,
        }
    )
    assert any("engineering" in i.lower() for i in issues), issues
