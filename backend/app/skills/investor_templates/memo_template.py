"""
Investment Memo template — deterministic DOCX renderer.

Pulls content from BP cards by tab name + card title. If a card is missing
the section is rendered with "_(no content provided)_" so the investor sees
exactly what gaps exist instead of fabricated text.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Any, Dict, List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor


# Tab/card pull priorities. We try matches in order; first non-empty wins.
SECTION_SOURCES: Dict[str, List[tuple[str, str]]] = {
    "Snapshot": [
        ("Executive Summary", "Executive Summary"),
        ("Executive Summary", "Company Overview"),
    ],
    "Problem & Market": [
        ("Problem & Solution", "Problem Statement"),
        ("Market Analysis", "Market Size"),
        ("Market Analysis", "Market Opportunity"),
    ],
    "Solution & Moat": [
        ("Problem & Solution", "Solution"),
        ("Problem & Solution", "Solution Overview"),
        ("Market Analysis", "Competitive Landscape"),
    ],
    "Team": [
        ("Team", "Founders"),
        ("Team", "Team Overview"),
        ("Team", "Leadership"),
    ],
    "Traction & Financials": [
        ("Financials", "Revenue Projections"),
        ("Financials", "Financial Highlights"),
        ("Go-to-Market", "Traction"),
    ],
    "Ask & Use of Funds": [
        ("Funding", "Ask"),
        ("Funding", "Use of Funds"),
        ("Funding Request", "Ask"),
        ("Funding Request", "Use of Funds"),
    ],
    "Risks": [
        ("Risks", "Key Risks"),
        ("Risks", "Risk Factors"),
        ("Operations", "Risks"),
    ],
}


def render_memo(bp: Dict[str, Any], investor: Optional[Dict[str, Any]] = None) -> bytes:
    """Render a one-page investment memo DOCX from a BP structure.

    Args:
        bp: BP structure as returned by `neo4j_agent.get_bp_structure`.
        investor: optional investor profile dict (name, firm, thesis_md).

    Returns:
        The DOCX file content as bytes.
    """
    doc = Document()
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    # Title
    t = doc.add_heading(bp.get("title") or "Investment Memo", level=1)
    t.alignment = WD_ALIGN_PARAGRAPH.LEFT

    # Metadata line
    meta = doc.add_paragraph()
    meta_text = []
    if bp.get("entrepreneur_name"):
        meta_text.append(f"Founder: {bp['entrepreneur_name']}")
    if bp.get("company"):
        meta_text.append(f"Company: {bp['company']}")
    if bp.get("industry"):
        meta_text.append(f"Industry: {bp['industry']}")
    meta_text.append(f"Memo date: {datetime.utcnow():%Y-%m-%d}")
    run = meta.add_run(" · ".join(meta_text))
    run.italic = True
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    if investor:
        ip = doc.add_paragraph()
        irun = ip.add_run(
            f"Prepared for: {investor.get('name', '(investor)')}"
            + (f" · {investor['firm']}" if investor.get("firm") else "")
        )
        irun.italic = True
        irun.font.size = Pt(9)
        irun.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    doc.add_paragraph()

    # Build a quick lookup of card content
    cards_by_loc = _flatten_cards(bp)

    for section, sources in SECTION_SOURCES.items():
        doc.add_heading(section, level=2)
        content = _first_match(cards_by_loc, sources)
        if content:
            for paragraph in _split_paragraphs(content):
                p = doc.add_paragraph(paragraph)
                p.paragraph_format.space_after = Pt(6)
        else:
            p = doc.add_paragraph()
            r = p.add_run("(no content provided)")
            r.italic = True
            r.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

    # Recommendation placeholder
    doc.add_heading("Recommendation", level=2)
    rec = doc.add_paragraph()
    rec_run = rec.add_run(
        "Investor to fill in based on review. The agent's `draft_investment_memo` "
        "tool can produce a starter recommendation grounded in the cards above."
    )
    rec_run.italic = True
    rec_run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

    # Save to bytes
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ─── helpers ────────────────────────────────────────────────────────────


def _flatten_cards(bp: Dict[str, Any]) -> Dict[tuple[str, str], str]:
    """Build a {(tab_name, card_title): content_md} map. Case-insensitive."""
    out: Dict[tuple[str, str], str] = {}
    for tab in bp.get("tabs", []):
        tab_name = (tab.get("name") or "").strip()
        for card in tab.get("cards", []):
            title = (card.get("title") or "").strip()
            content = (card.get("content_md") or "").strip()
            if not content:
                continue
            out[(tab_name.lower(), title.lower())] = content
    return out


def _first_match(
    cards: Dict[tuple[str, str], str], sources: List[tuple[str, str]]
) -> Optional[str]:
    for tab, card in sources:
        v = cards.get((tab.lower(), card.lower()))
        if v:
            return v
    return None


def _split_paragraphs(text: str) -> List[str]:
    """Split markdown content into paragraphs by blank lines, stripping
    markdown markers we can't render meaningfully in plain DOCX."""
    chunks = [c.strip() for c in text.split("\n\n") if c.strip()]
    cleaned = []
    for c in chunks:
        # Strip leading markdown markers per line
        lines = []
        for line in c.splitlines():
            ls = line.lstrip()
            if ls.startswith("#"):
                ls = ls.lstrip("#").strip()
            elif ls.startswith(("- ", "* ", "+ ")):
                ls = "• " + ls[2:]
            lines.append(ls)
        cleaned.append("\n".join(lines))
    return cleaned
