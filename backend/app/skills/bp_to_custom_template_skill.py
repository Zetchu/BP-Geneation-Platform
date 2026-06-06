"""
BP → Custom Template Skill.

Orchestrates the bank flow: investor selects an XLSX template (and
optionally one or more methodology docs) → agent fills the template
from the entrepreneur's BP content → output saved as artefact in
investor storage.

Pipeline (single-pass for v1; iteration loop is roadmap):
  1. Parse template structure (`parse_xlsx_template`)
  2. Pull BP cards (visibility-gated)
  3. Pull methodology text (if any) as guidance
  4. Single LLM call: map every field → BP content, transformed to the
     field's expected style/type
  5. Fill the template (formulas preserved)
  6. Save filled file to investor storage as `kind=artefact`
  7. Build a gaps report (fields the LLM couldn't fill)

The LLM prompt is grounded — every filled value is annotated with the
source card title. This back-link is also written into the gaps report.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agents.neo4j_agent import get_neo4j_agent
from app.services.investor_storage_service import get_investor_storage_service
from app.services.tagging_service import _call_kimi_json
from app.services.visibility_service import get_visibility_service
from app.skills.doc_extraction_skill import DocExtractionSkill
from app.skills.investor_template_parser_skill import (
    fill_xlsx_template,
    parse_template,
)

logger = logging.getLogger(__name__)


def _bp_to_text(structure: Dict[str, Any], max_chars: int = 12000) -> str:
    """Flatten BP into a markdown blob the LLM can reason over."""
    lines: List[str] = []
    lines.append(f"# {structure.get('title', '')}")
    company = structure.get("company") or "(unknown)"
    entrepreneur = structure.get("entrepreneur_name") or "(unknown)"
    lines.append(f"_Founder: {entrepreneur} · Company: {company}_")
    if structure.get("teaser_md"):
        lines.append(f"\n**Teaser:** {structure['teaser_md']}\n")
    for tab in structure.get("tabs", []):
        lines.append(f"\n## {tab.get('name', '(untitled tab)')}")
        for card in tab.get("cards", []):
            lines.append(f"\n### {card.get('title', '(untitled card)')}")
            content = (card.get("content_md") or "").strip()
            lines.append(content if content else "_(empty)_")
    text = "\n".join(lines)
    return text[:max_chars]


async def _read_methodology_text(
    investor_id: str,
    file_ids: List[str],
    max_chars_each: int = 4000,
) -> str:
    """Pull the first chunk of text from each methodology doc."""
    if not file_ids:
        return ""
    storage = get_investor_storage_service()
    skill = DocExtractionSkill(config={})
    out: List[str] = []
    for fid in file_ids:
        meta = await storage.get_file(investor_id, fid)
        if not meta:
            continue
        sp = meta.get("storage_path")
        if not sp or not os.path.exists(sp):
            continue
        try:
            r = await skill._extract_from_document(sp, meta.get("name", ""))
            if r.is_success:
                txt = (r.data or {}).get("raw_text", "")[:max_chars_each]
                out.append(f"[METHODOLOGY: {meta.get('name')}]\n{txt}")
        except Exception as e:
            logger.warning(f"methodology extract failed for {meta.get('name')}: {e}")
    return "\n\n".join(out)


_MAP_SYSTEM = """You map a fillable Excel template's fields to content from a business plan.

For each field in the template, you return either:
  - The exact value to write (string/number/percentage as appropriate for the field's type), AND the BP card title you drew it from
  - null, if no BP content fits — the field will be marked as a gap

Return STRICT JSON:
{
  "fills": {
    "<sheet_name>": {
      "<cell_coord>": {"value": <string|number|null>, "source": "<card title or null>"}
    }, ...
  }
}

Rules:
- Number fields → return JSON numbers (no $ or % characters in the value)
- Percentage fields → return decimals (0.78 not 78%) UNLESS the template label says it expects "78%" style
- Text-short → max 60 chars, terse
- Text-long → 1-3 sentences, factual
- Date → "YYYY-MM-DD"
- If the methodology gives specific guidance (strict / lenient / required sections), follow it
- The user's freeform `instructions` override defaults when in conflict
- NEVER invent numbers. If the BP doesn't have it, set value=null

Return JSON only, no prose."""


async def transform_bp_to_template(
    *,
    investor_id: str,
    bp_id: str,
    template_file_id: str,
    methodology_file_ids: Optional[List[str]] = None,
    instructions: str = "",
) -> Dict[str, Any]:
    """Full pipeline. Returns a dict with artefact_id, filled_count,
    gaps, and the source mapping."""
    storage = get_investor_storage_service()
    methodology_file_ids = methodology_file_ids or []

    # 1. Visibility check
    if not await get_visibility_service().is_visible_to(bp_id, investor_id):
        raise PermissionError("BP not visible to this investor")

    # 2. Load template
    template_meta = await storage.get_file(investor_id, template_file_id)
    if not template_meta:
        raise FileNotFoundError("Template file not found in storage")
    template_path = template_meta.get("storage_path")
    if not template_path or not os.path.exists(template_path):
        raise FileNotFoundError("Template file missing on disk")
    parsed = parse_template(template_path)
    if not parsed.get("sheets"):
        raise ValueError("Template has no fillable fields. Make sure col A holds labels.")

    # 3. Load BP content
    bp = await get_neo4j_agent().get_bp_structure(bp_id)
    if not bp:
        raise FileNotFoundError("Business plan not found")
    bp_text = _bp_to_text(bp)

    # 4. Load methodology guidance
    methodology_text = await _read_methodology_text(investor_id, methodology_file_ids)

    # 5. LLM mapping pass
    user_prompt = (
        f"Template structure (sheets and fillable fields):\n"
        f"{json.dumps(parsed['sheets'], indent=2)}\n\n"
        f"Business plan content:\n{bp_text}\n\n"
        + (f"Methodology guidance:\n{methodology_text}\n\n" if methodology_text else "")
        + (f"User instructions: {instructions}\n\n" if instructions else "")
        + "Fill every field you can from the BP. Return JSON now."
    )
    parsed_resp = await _call_kimi_json(_MAP_SYSTEM, user_prompt)
    if not parsed_resp or "fills" not in parsed_resp:
        raise RuntimeError("LLM mapping pass returned no fills.")

    # 6. Reduce to {sheet: {cell: value}} for the writer
    raw_fills: Dict[str, Dict[str, Any]] = parsed_resp.get("fills", {}) or {}
    pure_fills: Dict[str, Dict[str, Any]] = {}
    sources: Dict[str, Dict[str, str]] = {}  # for the gaps report
    for sheet_name, cells in raw_fills.items():
        if not isinstance(cells, dict):
            continue
        for coord, payload in cells.items():
            if not isinstance(payload, dict):
                continue
            v = payload.get("value")
            if v is None:
                continue
            pure_fills.setdefault(sheet_name, {})[coord] = v
            sources.setdefault(sheet_name, {})[coord] = str(payload.get("source") or "")

    # 7. Apply fills to a temp copy
    out_filename = (
        f"{Path(template_meta['name']).stem}__filled_for_"
        f"{(bp.get('title') or 'bp').replace(' ', '_')[:40]}__"
        f"{datetime.utcnow():%Y%m%d-%H%M%S}.xlsx"
    )
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
        tmp_path = tf.name
    try:
        written = fill_xlsx_template(template_path, tmp_path, pure_fills)
        with open(tmp_path, "rb") as fh:
            content = fh.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    # 8. Upload as artefact
    artefact = await storage.upload_file(
        investor_id=investor_id,
        filename=out_filename,
        binary_content=content,
        kind="artefact",
        source="agent_transform",
        created_by="agent",
    )

    # 9. Build gaps report
    gaps: List[Dict[str, str]] = []
    for sheet in parsed["sheets"]:
        for f in sheet["fields"]:
            sn = sheet["name"]
            if sn not in pure_fills or f["cell"] not in pure_fills[sn]:
                gaps.append(
                    {
                        "sheet": sn,
                        "cell": f["cell"],
                        "label": f["label"],
                        "type": f["type"],
                    }
                )

    return {
        "artefact_id": artefact["id"],
        "artefact_filename": out_filename,
        "filled_count": len(written),
        "fields_total": parsed["total_fields"],
        "gaps": gaps,
        "sources": sources,  # cell → source card title (for audit)
    }
