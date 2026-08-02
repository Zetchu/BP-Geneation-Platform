"""
Unit tests for the BP readiness engine (`app.services.readiness_service`) and
the canonical spec (`app.core.bp_spec`).

`neo4j_agent.get_bp_structure` is monkeypatched so these run with no database.
Run from the backend dir:  ``python -m pytest tests/test_readiness_service.py``
"""

import asyncio

import pytest

from app.core import bp_spec
from app.services.readiness_service import ReadinessService


def _run(coro):
    return asyncio.run(coro)


def _tab(slug, name, cards):
    return {"slug": slug, "name": name, "cards": cards}


def _card(title, content):
    return {"title": title, "content_md": content}


@pytest.fixture
def patch_bp(monkeypatch):
    """Return a helper that installs a fake get_bp_structure result."""

    def _apply(structure):
        from app.agents import neo4j_agent as mod

        async def fake_get(_bp_id):
            return structure

        monkeypatch.setattr(mod.neo4j_agent, "get_bp_structure", fake_get)

    return _apply


# ── canonical spec consolidation ─────────────────────────────────────────

def test_default_tabs_matches_spec():
    tabs = bp_spec.default_tabs()
    assert [t["slug"] for t in tabs] == [s.slug for s in bp_spec.BP_SPEC]
    assert [t["name"] for t in tabs] == [s.name for s in bp_spec.BP_SPEC]
    # Byte-identical to the historical DEFAULT_TABS first entry.
    assert tabs[0] == {
        "name": "Executive Summary",
        "slug": "executive-summary",
        "order_index": 0,
        "icon": "FileText",
    }
    assert len(bp_spec.BP_SPEC) == 8


# ── readiness scoring ────────────────────────────────────────────────────

def test_missing_bp_returns_unknown(patch_bp):
    patch_bp(None)
    r = _run(ReadinessService().compute_readiness("nope"))
    assert r["overall"] == 0
    assert r["verdict"] == "unknown"
    assert r["sections"] == []


def test_empty_bp_all_sections_missing(patch_bp):
    patch_bp({"tabs": []})
    r = _run(ReadinessService().compute_readiness("x"))
    assert r["overall"] == 0
    assert len(r["sections"]) == len(bp_spec.BP_SPEC)
    assert all(s["status"] == "missing" for s in r["sections"])
    # Every section shows up in the "what's missing" checklist.
    assert len(r["whats_missing"]) == len(bp_spec.BP_SPEC)


def test_rich_bp_scores_high_and_has_solid_sections(patch_bp):
    rich = "**Revenue** grows to $100,000 at 40% margin.\n- key point\n" * 40
    tabs = [_tab(s.slug, s.name, [_card("c", rich)]) for s in bp_spec.BP_SPEC]
    patch_bp({"tabs": tabs})
    r = _run(ReadinessService().compute_readiness("x"))
    assert r["overall"] > 50
    assert any(s["status"] == "solid" for s in r["sections"])


def test_investor_ready_is_reachable(patch_bp):
    """A maximal plan must be able to reach the 'investor_ready' verdict.
    Regression: raw _score_quality ceilings (0.85/0.70) made 80+ impossible
    until scores were normalized by their achievable maximum."""
    rich = "**Revenue** grows to $100,000 at 40% margin.\n- key point\n" * 40
    tabs = [_tab(s.slug, s.name, [_card("c", rich)]) for s in bp_spec.BP_SPEC]
    patch_bp({"tabs": tabs})
    r = _run(ReadinessService().compute_readiness("x"))
    assert r["overall"] >= 80, r["overall"]
    assert r["verdict"] == "investor_ready"


def test_one_missing_section_is_flagged(patch_bp):
    filled = "word " * 250
    tabs = [
        _tab(s.slug, s.name, [_card("c", filled)])
        for s in bp_spec.BP_SPEC
        if s.slug != "funding-request"
    ]
    patch_bp({"tabs": tabs})
    r = _run(ReadinessService().compute_readiness("x"))
    fr = next(s for s in r["sections"] if s["slug"] == "funding-request")
    assert fr["status"] == "missing"
    assert "funding-request" in [w["slug"] for w in r["whats_missing"]]


def test_score_is_deterministic(patch_bp):
    body = "We sell software. " * 30
    tabs = [_tab(s.slug, s.name, [_card("c", body)]) for s in bp_spec.BP_SPEC]
    patch_bp({"tabs": tabs})
    a = _run(ReadinessService().compute_readiness("x"))
    b = _run(ReadinessService().compute_readiness("x"))
    assert a["overall"] == b["overall"]
    assert [s["score"] for s in a["sections"]] == [s["score"] for s in b["sections"]]
