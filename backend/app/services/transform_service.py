"""
Transform Service — applies an investor template to a BP and stores the
resulting artefact.

Storage: local filesystem under `<storage_root>/investor_artefacts/`. Each
artefact gets a `:InvestorArtefact` node in Neo4j with metadata + a path
pointer (NOT the content — files live on disk).

This is deliberately lighter than generalising the Data Room service: the
investor side has different access semantics (artefacts are private to the
investor, not BP-scoped), so we get a small, purpose-built path.
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agents.neo4j_agent import get_neo4j_agent
from app.core.neo4j_db import neo4j_conn
from app.services.investor_service import get_investor_service
from app.services.visibility_service import get_visibility_service
from app.skills.investor_templates import TEMPLATES

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

# Mirror the data_room_service pattern: <backend>/investor-artefacts
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
ARTEFACT_ROOT = _BACKEND_ROOT / "investor-artefacts"
ARTEFACT_ROOT.mkdir(parents=True, exist_ok=True)


def _artefact_root() -> Path:
    return ARTEFACT_ROOT


class TransformService:
    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    async def list_templates(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": tid,
                "label": t["label"],
                "description": t["description"],
                "extension": t["extension"],
            }
            for tid, t in TEMPLATES.items()
        ]

    async def transform(
        self,
        investor_id: str,
        bp_id: str,
        template_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Run a template against a BP. Visibility-gated.

        Returns the artefact metadata or None if the BP isn't visible /
        template_id is unknown.
        """
        template = TEMPLATES.get(template_id)
        if template is None:
            raise ValueError(f"Unknown template '{template_id}'")

        # Visibility gate
        vsvc = get_visibility_service()
        if not vsvc.is_available():
            raise RuntimeError("Neo4j unavailable")
        if not await vsvc.is_visible_to(bp_id, investor_id):
            return None

        bp = await get_neo4j_agent().get_bp_structure(bp_id)
        if bp is None:
            return None
        investor = await get_investor_service().get_investor(investor_id)

        # Render — the scorecard additionally gets AI-suggested scores so
        # the sheet doesn't arrive with an empty score column (the investor
        # overwrites any cell; failure to score is non-fatal).
        render_kwargs: Dict[str, Any] = {}
        if template_id == "scorecard":
            scores = await self._suggest_axis_scores(bp)
            if scores:
                render_kwargs["suggested_scores"] = scores
        content = template["render_fn"](bp, investor, **render_kwargs)
        if not isinstance(content, (bytes, bytearray)):
            raise RuntimeError("Template did not return bytes")

        # Save to disk
        artefact_id = str(uuid.uuid4())
        ext = template["extension"]
        bp_title = (bp.get("title") or "untitled").strip()[:50].replace("/", "-")
        filename = f"{template_id}__{bp_title}__{artefact_id[:8]}.{ext}"
        target = _artefact_root() / filename
        target.write_bytes(bytes(content))

        # Persist metadata in Neo4j
        rec = await self._record_artefact(
            artefact_id=artefact_id,
            investor_id=investor_id,
            bp_id=bp_id,
            template_id=template_id,
            template_label=template["label"],
            filename=filename,
            mime=template["mime"],
            size=len(content),
            title=f"{template['label']} — {bp_title}",
        )

        # Mirror into investor storage so the artefact shows up on the
        # "My storage" page too (the custom doc_ids transform path already
        # saves there — see bp_to_custom_template_skill). Non-fatal: the
        # artefact itself is already persisted above.
        try:
            from app.services.investor_storage_service import (
                get_investor_storage_service,
            )

            await get_investor_storage_service().upload_file(
                investor_id=investor_id,
                filename=filename,
                binary_content=bytes(content),
                kind="artefact",
                source="agent_transform",
                created_by="agent",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Transform artefact %s saved, but mirroring to investor "
                "storage failed: %s",
                artefact_id,
                exc,
            )
        return rec

    async def _suggest_axis_scores(self, bp: Dict[str, Any]) -> Optional[Dict[int, int]]:
        """One-shot LLM pass suggesting a 0-10 score per scorecard axis.

        Uses the same evidence the template will print, so the suggested
        score and the evidence column always agree. Returns {axis_no:
        score} or None on any failure — the scorecard then ships with an
        empty score column exactly as before.
        """
        try:
            from app.services.tagging_service import _call_kimi_json
            from app.skills.investor_templates.scorecard_template import AXES
            from app.skills.investor_templates.card_resolver import build_index, resolve

            idx = build_index(bp)
            lines = []
            for n, (label, _w, sources, keywords) in enumerate(AXES, start=1):
                evidence = resolve(idx, sources, content_keywords=keywords)
                snippet = (evidence or "").strip()[:800] or "(no evidence found)"
                lines.append(f"### Axis {n}: {label}\n{snippet}")
            result = await _call_kimi_json(
                system_prompt=(
                    "You are a seed-stage investment analyst. For each axis you are "
                    "given evidence extracted from a business plan. Score each axis "
                    "from 0 (very weak / absent) to 10 (exceptional), judging ONLY "
                    "the evidence shown. Use null when there is no evidence to "
                    "judge. Respond with JSON only: "
                    '{"scores": {"1": <0-10 or null>, ..., "10": <0-10 or null>}}'
                ),
                user_prompt="\n\n".join(lines),
            )
            raw = (result or {}).get("scores") or {}
            scores: Dict[int, int] = {}
            for k, v in raw.items():
                if v is None:
                    continue
                try:
                    n = int(k)
                    s = int(round(float(v)))
                except (TypeError, ValueError):
                    continue
                if 1 <= n <= len(AXES) and 0 <= s <= 10:
                    scores[n] = s
            return scores or None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Scorecard score suggestion failed (non-fatal): %s", exc)
            return None

    async def _record_artefact(
        self,
        *,
        artefact_id: str,
        investor_id: str,
        bp_id: str,
        template_id: str,
        template_label: str,
        filename: str,
        mime: str,
        size: int,
        title: str,
    ) -> Dict[str, Any]:
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        CREATE (a:InvestorArtefact {
            id: $artefact_id,
            platform: $platform,
            template_id: $template_id,
            template_label: $template_label,
            filename: $filename,
            title: $title,
            mime: $mime,
            size: $size,
            created_at: datetime()
        })
        CREATE (i)-[:HAS_ARTEFACT]->(a)
        CREATE (a)-[:DERIVED_FROM]->(bp)
        RETURN a.id AS id, a.template_id AS template_id, a.template_label AS template_label,
               a.filename AS filename, a.title AS title, a.mime AS mime, a.size AS size,
               toString(a.created_at) AS created_at,
               bp.id AS bp_id, bp.title AS bp_title
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "bp_id": bp_id,
                "artefact_id": artefact_id,
                "template_id": template_id,
                "template_label": template_label,
                "filename": filename,
                "title": title,
                "mime": mime,
                "size": size,
            },
        )
        return rows[0] if rows else {}

    async def list_artefacts(self, investor_id: str) -> List[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return []
        # Also resolve the founder behind the source BP. An investor
        # accumulates artefacts across many companies, so "Deal Scorecard —
        # plan" on its own doesn't say whose deal it is. The
        # (:Entrepreneur)-[:HAS_BP]->(bp) edge is the same one
        # visibility_service already depends on, so this is one extra hop
        # rather than new schema.
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
              -[:HAS_ARTEFACT]->(a:InvestorArtefact)
        OPTIONAL MATCH (a)-[:DERIVED_FROM]->(bp:BusinessPlan)
        OPTIONAL MATCH (e:Entrepreneur {platform: $platform})-[:HAS_BP]->(bp)
        RETURN a.id AS id, a.template_id AS template_id, a.template_label AS template_label,
               a.filename AS filename, a.title AS title, a.mime AS mime, a.size AS size,
               toString(a.created_at) AS created_at,
               bp.id AS bp_id, bp.title AS bp_title,
               e.id AS entrepreneur_id, e.name AS entrepreneur_name,
               e.company AS company
        ORDER BY a.created_at DESC
        """
        return await neo4j_conn.execute_query(
            query, {"investor_id": investor_id, "platform": PLATFORM}
        )

    async def get_artefact(
        self, investor_id: str, artefact_id: str
    ) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return None
        query = """
        MATCH (i:Investor {id: $investor_id, platform: $platform})
              -[:HAS_ARTEFACT]->(a:InvestorArtefact {id: $artefact_id})
        RETURN a.id AS id, a.template_id AS template_id, a.template_label AS template_label,
               a.filename AS filename, a.title AS title, a.mime AS mime, a.size AS size,
               toString(a.created_at) AS created_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "artefact_id": artefact_id,
            },
        )
        return rows[0] if rows else None

    async def delete_artefact(self, investor_id: str, artefact_id: str) -> bool:
        meta = await self.get_artefact(investor_id, artefact_id)
        if not meta:
            return False
        path = _artefact_root() / meta["filename"]
        try:
            if path.exists():
                path.unlink()
        except OSError:
            logger.warning(f"Could not delete artefact file {path}")
        await neo4j_conn.execute_query(
            """
            MATCH (i:Investor {id: $investor_id, platform: $platform})
                  -[:HAS_ARTEFACT]->(a:InvestorArtefact {id: $artefact_id})
            DETACH DELETE a
            """,
            {
                "platform": PLATFORM,
                "investor_id": investor_id,
                "artefact_id": artefact_id,
            },
        )
        return True

    def artefact_path(self, filename: str) -> Path:
        """Build the on-disk path. Caller is responsible for verifying
        ownership via Neo4j first."""
        return _artefact_root() / filename


# ─── singleton ──────────────────────────────────────────────────────────


_transform_service: Optional[TransformService] = None


def get_transform_service() -> TransformService:
    global _transform_service
    if _transform_service is None:
        _transform_service = TransformService()
    return _transform_service
