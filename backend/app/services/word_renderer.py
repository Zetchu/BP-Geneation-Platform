"""
Word (.docx) renderer for business plans.

Deterministic — no LLM involvement. Reads `neo4j_agent.get_bp_structure(bp_id)`
and produces a professionally-formatted `.docx` with:

 - Cover page (company, entrepreneur, date, confidentiality banner)
 - Table of contents (manual — one line per tab)
 - One H1 per BP tab
 - One H2 per card inside the tab
 - Markdown content converted to docx paragraphs, lists, tables, bold/italic
 - Footer with page numbers + confidentiality notice

Scope: covers the Markdown subset the BP agent produces — ATX headers
(`#`/`##`/`###`), **bold**, *italic*, `code`, unordered (`- `) and ordered
(`1. `) lists, GFM tables, horizontal rules, and blockquotes (`> `).

Output: `bytes` of the `.docx` file so the caller can hand it to the Data
Room upload pipeline without touching disk.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt, RGBColor

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Styling helpers
# ---------------------------------------------------------------------------

BODY_FONT = "Calibri"
CODE_FONT = "Consolas"
COLOR_HEADING_PRIMARY = RGBColor(0x1F, 0x3A, 0x5F)  # deep navy — matches template palette
COLOR_HEADING_SECONDARY = RGBColor(0x34, 0x4E, 0x76)
COLOR_BODY = RGBColor(0x21, 0x25, 0x29)
COLOR_MUTED = RGBColor(0x6C, 0x75, 0x7D)
COLOR_ACCENT = RGBColor(0xC9, 0xA8, 0x27)  # muted gold


def _configure_styles(doc: Document) -> None:
    """Configure default styles: body font, heading sizes/colors, code font."""
    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(11)
    normal.font.color.rgb = COLOR_BODY

    for name, size, color in (
        ("Heading 1", 20, COLOR_HEADING_PRIMARY),
        ("Heading 2", 14, COLOR_HEADING_SECONDARY),
        ("Heading 3", 12, COLOR_HEADING_SECONDARY),
    ):
        try:
            s = doc.styles[name]
            s.font.name = BODY_FONT
            s.font.size = Pt(size)
            s.font.bold = True
            s.font.color.rgb = color
        except KeyError:  # style missing in this docx build — ignore
            pass


def _add_page_number_footer(section, text_prefix: str = "CONFIDENTIAL"):
    """Put 'CONFIDENTIAL — Page X of Y' centred in the footer."""
    footer = section.footer
    para = footer.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = para.add_run(f"{text_prefix} — Page ")
    run.font.size = Pt(9)
    run.font.color.rgb = COLOR_MUTED

    # Field code: PAGE
    fldChar1 = OxmlElement("w:fldChar")
    fldChar1.set(qn("w:fldCharType"), "begin")
    instrText = OxmlElement("w:instrText")
    instrText.set(qn("xml:space"), "preserve")
    instrText.text = "PAGE"
    fldChar2 = OxmlElement("w:fldChar")
    fldChar2.set(qn("w:fldCharType"), "end")
    run_elem = para.add_run().element
    run_elem.append(fldChar1)
    run_elem.append(instrText)
    run_elem.append(fldChar2)

    run2 = para.add_run(" of ")
    run2.font.size = Pt(9)
    run2.font.color.rgb = COLOR_MUTED

    fldChar3 = OxmlElement("w:fldChar")
    fldChar3.set(qn("w:fldCharType"), "begin")
    instrText2 = OxmlElement("w:instrText")
    instrText2.set(qn("xml:space"), "preserve")
    instrText2.text = "NUMPAGES"
    fldChar4 = OxmlElement("w:fldChar")
    fldChar4.set(qn("w:fldCharType"), "end")
    run3_elem = para.add_run().element
    run3_elem.append(fldChar3)
    run3_elem.append(instrText2)
    run3_elem.append(fldChar4)


# ---------------------------------------------------------------------------
# Markdown parsing (focused subset, not a full CommonMark impl)
# ---------------------------------------------------------------------------

_INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
_INLINE_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_INLINE_CODE = re.compile(r"`([^`]+?)`")


def _render_inline_runs(paragraph, text: str) -> None:
    """Render Markdown inline formatting (**bold**, *italic*, `code`) into runs."""
    # Tokenise into (style_tuple, text) segments
    segments: List[Tuple[Dict[str, bool], str]] = [({"bold": False, "italic": False, "code": False}, text)]

    def _apply(pattern: re.Pattern, flag: str):
        new_segs: List[Tuple[Dict[str, bool], str]] = []
        for style, seg in segments:
            last = 0
            for m in pattern.finditer(seg):
                if m.start() > last:
                    new_segs.append((style, seg[last:m.start()]))
                inner_style = dict(style)
                inner_style[flag] = True
                new_segs.append((inner_style, m.group(1)))
                last = m.end()
            if last < len(seg):
                new_segs.append((style, seg[last:]))
        segments.clear()
        segments.extend(new_segs)

    _apply(_INLINE_BOLD, "bold")
    _apply(_INLINE_ITALIC, "italic")
    _apply(_INLINE_CODE, "code")

    for style, txt in segments:
        if not txt:
            continue
        run = paragraph.add_run(txt)
        run.bold = style["bold"]
        run.italic = style["italic"]
        if style["code"]:
            run.font.name = CODE_FONT
            run.font.size = Pt(10)


def _add_markdown(doc: Document, md: str) -> None:
    """Render a single card's markdown content into the document."""
    if not md or not md.strip():
        return

    lines = md.splitlines()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Horizontal rule
        if re.fullmatch(r"[-*_]{3,}", stripped):
            p = doc.add_paragraph()
            pPr = p._p.get_or_add_pPr()
            pBdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:color"), "CCCCCC")
            pBdr.append(bottom)
            pPr.append(pBdr)
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            i += 1
            code_lines: List[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # consume closing fence
            p = doc.add_paragraph()
            run = p.add_run("\n".join(code_lines))
            run.font.name = CODE_FONT
            run.font.size = Pt(10)
            continue

        # ATX heading
        m = re.match(r"^(#{1,6})\s+(.*)", stripped)
        if m:
            level = len(m.group(1))
            doc_level = min(level + 1, 4)  # card heading already H2 → content uses H3+
            doc.add_heading(m.group(2).strip(), level=doc_level)
            i += 1
            continue

        # Blockquote
        if stripped.startswith("> "):
            quote_chunks: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_chunks.append(lines[i].strip()[1:].lstrip())
                i += 1
            p = doc.add_paragraph(style="Intense Quote") if "Intense Quote" in [s.name for s in doc.styles] else doc.add_paragraph()
            _render_inline_runs(p, " ".join(quote_chunks))
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                item_text = re.sub(r"^[-*+]\s+", "", lines[i].strip())
                p = doc.add_paragraph(style="List Bullet")
                _render_inline_runs(p, item_text)
                i += 1
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                p = doc.add_paragraph(style="List Number")
                _render_inline_runs(p, item_text)
                i += 1
            continue

        # GFM Table: header | col | col \n --- | --- | --- \n rows
        if "|" in stripped and i + 1 < n and re.fullmatch(r"[\s|:\-]+", lines[i + 1].strip()):
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2  # skip header + separator
            rows: List[List[str]] = []
            while i < n and "|" in lines[i].strip():
                row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(row)
                i += 1
            _add_table(doc, header_cells, rows)
            continue

        # Blank line
        if stripped == "":
            i += 1
            continue

        # Plain paragraph — merge adjacent non-blank lines
        para_lines = [line]
        i += 1
        while i < n and lines[i].strip() and not _starts_block(lines[i].strip()):
            para_lines.append(lines[i])
            i += 1
        p = doc.add_paragraph()
        _render_inline_runs(p, " ".join(pl.strip() for pl in para_lines))


def _starts_block(stripped: str) -> bool:
    """True if `stripped` is the first char of a block (heading, list, etc.)."""
    return (
        stripped.startswith("#")
        or stripped.startswith("- ")
        or stripped.startswith("* ")
        or stripped.startswith("+ ")
        or bool(re.match(r"^\d+\.\s+", stripped))
        or stripped.startswith("> ")
        or stripped.startswith("```")
        or re.fullmatch(r"[-*_]{3,}", stripped) is not None
        or "|" in stripped
    )


def _add_table(doc: Document, headers: List[str], rows: List[List[str]]) -> None:
    """Render a markdown table with a styled header row."""
    if not headers:
        return
    ncols = len(headers)
    tbl = doc.add_table(rows=1 + len(rows), cols=ncols)
    tbl.style = "Light Grid Accent 1" if "Light Grid Accent 1" in [s.name for s in doc.styles] else "Table Grid"

    hdr = tbl.rows[0].cells
    for j, h in enumerate(headers):
        hdr[j].text = ""
        para = hdr[j].paragraphs[0]
        _render_inline_runs(para, h)
        for run in para.runs:
            run.bold = True

    for i, row in enumerate(rows, start=1):
        cells = tbl.rows[i].cells
        for j in range(ncols):
            cells[j].text = ""
            val = row[j] if j < len(row) else ""
            _render_inline_runs(cells[j].paragraphs[0], val)


# ---------------------------------------------------------------------------
# Main renderer
# ---------------------------------------------------------------------------

def render_bp_docx(bp: Dict[str, Any]) -> bytes:
    """Render a BP structure dict into a .docx, returning the raw bytes.

    `bp` is the return shape of `neo4j_agent.get_bp_structure(bp_id)`:
        {id, title, status, entrepreneur_name, company,
         tabs: [{name, slug, cards: [{title, content_md, ...}]}]}
    """
    doc = Document()
    _configure_styles(doc)

    # Section setup: 1" margins
    section = doc.sections[0]
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(2.54)
    section.right_margin = Cm(2.54)
    _add_page_number_footer(section)

    title = bp.get("title") or "Business Plan"
    company = bp.get("company") or title
    entrepreneur = bp.get("entrepreneur_name") or ""

    # Cover page
    doc.add_paragraph()
    doc.add_paragraph()
    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = h.add_run(company)
    run.font.size = Pt(32)
    run.font.bold = True
    run.font.color.rgb = COLOR_HEADING_PRIMARY

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = subtitle.add_run("Business Plan")
    r2.font.size = Pt(16)
    r2.font.color.rgb = COLOR_HEADING_SECONDARY

    doc.add_paragraph()
    if entrepreneur:
        pe = doc.add_paragraph()
        pe.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r3 = pe.add_run(f"Prepared by {entrepreneur}")
        r3.font.size = Pt(12)
        r3.font.color.rgb = COLOR_MUTED

    pdate = doc.add_paragraph()
    pdate.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r4 = pdate.add_run(datetime.now(timezone.utc).strftime("%B %Y"))
    r4.font.size = Pt(12)
    r4.font.color.rgb = COLOR_MUTED

    for _ in range(4):
        doc.add_paragraph()
    confidential = doc.add_paragraph()
    confidential.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rc = confidential.add_run("CONFIDENTIAL — Prepared for investor review only")
    rc.font.size = Pt(9)
    rc.font.italic = True
    rc.font.color.rgb = COLOR_ACCENT

    # Page break
    doc.add_page_break()

    # Manual TOC
    doc.add_heading("Table of Contents", level=1)
    for i, tab in enumerate(bp.get("tabs") or [], start=1):
        tab_name = tab.get("name") or tab.get("slug") or f"Section {i}"
        card_titles = [c.get("title", "") for c in (tab.get("cards") or []) if c.get("title")]
        p = doc.add_paragraph()
        r = p.add_run(f"{i}. {tab_name}")
        r.bold = True
        r.font.color.rgb = COLOR_HEADING_SECONDARY
        if card_titles:
            sub = doc.add_paragraph()
            sub.paragraph_format.left_indent = Cm(0.75)
            rs = sub.add_run(" · ".join(card_titles))
            rs.font.size = Pt(10)
            rs.font.color.rgb = COLOR_MUTED

    doc.add_page_break()

    # Sections
    for tab in bp.get("tabs") or []:
        tab_name = tab.get("name") or tab.get("slug") or "Section"
        doc.add_heading(tab_name, level=1)
        cards = tab.get("cards") or []
        if not cards:
            p = doc.add_paragraph()
            rm = p.add_run("No content yet for this section.")
            rm.font.italic = True
            rm.font.color.rgb = COLOR_MUTED
        else:
            for card in cards:
                title_text = card.get("title") or ""
                if title_text:
                    doc.add_heading(title_text, level=2)
                content = card.get("content_md") or ""
                _add_markdown(doc, content)
        # Page break between tabs for a clean layout
        doc.add_page_break()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def render_bp_docx_to_file(bp: Dict[str, Any], output_path: str) -> str:
    """Convenience helper for callers that prefer a file-path API."""
    data = render_bp_docx(bp)
    with open(output_path, "wb") as f:
        f.write(data)
    logger.info(f"Wrote {len(data)} bytes to {output_path}")
    return output_path
