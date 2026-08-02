"""
BP readiness engine.

Deterministically scores a business plan against the canonical BP spec
(`app.core.bp_spec`) and returns a per-section + overall "investor-readiness"
report plus a concrete "what's missing" checklist. This is the surface that
guides a novice entrepreneur toward a plan they can actually pitch.

No LLM in the hot path — the score must be STABLE so the UI meter doesn't
flicker and the agent tool is cheap to call after every edit.

Reuses existing logic rather than re-implementing it:
  * ReviewSkill._score_quality  — per-section 0–1 quality heuristic
  * validators._check_*         — financial-consistency issues
  * neo4j_agent.get_bp_structure — canonical BP read shape
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from app.core.bp_spec import BP_SPEC, BPSection

logger = logging.getLogger(__name__)

# Map the 0–1 quality score + word count onto a coarse per-section status.
_SOLID_SCORE = 0.62

# _score_quality's achievable ceilings: 0.6 length + 0.05 structure + 0.05
# lists (+ 0.15 data bonus for data-backed sections). Without normalizing by
# these, a PERFECT plan tops out at 78/100 and 'investor_ready' (>=80) is
# mathematically unreachable.
_MAX_DATA_SCORE = 0.85
_MAX_TEXT_SCORE = 0.70


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


class ReadinessService:
    """Computes an investor-readiness report for a business plan."""

    def __init__(self) -> None:
        # BaseSkill just registers tools in __init__ — cheap to construct, no
        # network/LLM. We only use its pure `_score_quality` heuristic.
        from app.skills.review_skill import ReviewSkill

        self._review = ReviewSkill()

    async def compute_readiness(
        self, bp_id: str, bp: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Compute the readiness report.

        Pass a pre-fetched ``bp`` structure (from ``get_bp_structure``) to skip
        the internal read — the REST route already fetched it for its 404
        check, and re-reading every card's content per request is wasteful.
        """
        if bp is None:
            from app.agents.neo4j_agent import neo4j_agent

            try:
                bp = await neo4j_agent.get_bp_structure(bp_id)
            except Exception as e:  # pragma: no cover - defensive
                logger.warning("readiness: could not read BP %s: %s", bp_id, e)
                bp = None

        if not bp:
            return {
                "bp_id": bp_id,
                "overall": 0,
                "verdict": "unknown",
                "sections": [],
                "whats_missing": [],
                "financial_issues": [],
            }

        # Collect content by section slug + per-card text for the validators.
        content_by_slug: Dict[str, str] = {}
        card_texts: Dict[str, str] = {}
        all_parts: List[str] = []
        for tab in bp.get("tabs", []) or []:
            slug = tab.get("slug") or _slugify(tab.get("name", ""))
            parts: List[str] = []
            for card in tab.get("cards", []) or []:
                title = f"{tab.get('name', '')} / {card.get('title', '')}"
                content = card.get("content_md") or ""
                card_texts[title] = content
                parts.append(content)
                all_parts.append(content)
            content_by_slug[slug] = "\n\n".join(parts).strip()

        sections: List[Dict[str, Any]] = []
        whats_missing: List[Dict[str, Any]] = []
        weighted_sum = 0.0
        weight_total = 0.0

        for spec in BP_SPEC:
            content = content_by_slug.get(spec.slug, "")
            word_count = len(content.split())
            if word_count == 0:
                score = 0.0
                feedback = ["This section is empty."]
            else:
                res = await self._review._score_quality(content, spec.slug)
                data = getattr(res, "data", None) or {}
                score = float(data.get("score", 0.0))
                feedback = list(data.get("feedback", []))

            status = self._status(score, word_count, spec)
            # Aggregate on the NORMALIZED score (raw / achievable ceiling) so
            # the overall meter uses the full 0–100 range; per-section status
            # keeps using the raw score its threshold was tuned against.
            ceiling = _MAX_DATA_SCORE if spec.data_backed else _MAX_TEXT_SCORE
            weighted_sum += min(score / ceiling, 1.0) * spec.weight
            weight_total += spec.weight

            sections.append(
                {
                    "slug": spec.slug,
                    "name": spec.name,
                    "order": spec.order,
                    "status": status,
                    "score": round(score, 2),
                    "word_count": word_count,
                    "feedback": feedback,
                }
            )

            if status in ("missing", "thin"):
                whats_missing.append(
                    {
                        "slug": spec.slug,
                        "section": spec.name,
                        "severity": "high" if status == "missing" else "medium",
                        "prompt": spec.missing_prompt,
                        "signals": list(spec.signals),
                    }
                )

        financial_issues = self._financial_issues(card_texts, "\n\n".join(all_parts))
        for issue in financial_issues:
            whats_missing.append(
                {
                    "slug": "financials",
                    "section": "Financials",
                    "severity": "high",
                    "prompt": issue,
                    "signals": [],
                }
            )

        overall = round(100 * (weighted_sum / weight_total)) if weight_total else 0
        return {
            "bp_id": bp_id,
            "overall": overall,
            "verdict": self._verdict(overall, financial_issues),
            "sections": sections,
            "whats_missing": whats_missing,
            "financial_issues": financial_issues,
        }

    @staticmethod
    def _status(score: float, word_count: int, spec: BPSection) -> str:
        if word_count < 15:
            return "missing"
        if score >= _SOLID_SCORE and word_count >= int(spec.solid_words * 0.6):
            return "solid"
        return "thin"

    @staticmethod
    def _financial_issues(card_texts: Dict[str, str], all_text: str) -> List[str]:
        try:
            from app.deepagents.validators import (
                _check_equity_math,
                _check_ltv_cac,
                _check_use_of_funds,
            )

            issues: List[str] = []
            issues.extend(_check_equity_math(all_text))
            issues.extend(_check_use_of_funds(card_texts))
            issues.extend(_check_ltv_cac(all_text))
            return issues
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("readiness: financial checks failed: %s", e)
            return []

    @staticmethod
    def _verdict(overall: int, financial_issues: List[str]) -> str:
        if financial_issues:
            return "needs_fixes"
        if overall >= 80:
            return "investor_ready"
        if overall >= 55:
            return "getting_there"
        return "early"


_readiness_service: Optional[ReadinessService] = None


def get_readiness_service() -> ReadinessService:
    global _readiness_service
    if _readiness_service is None:
        _readiness_service = ReadinessService()
    return _readiness_service
