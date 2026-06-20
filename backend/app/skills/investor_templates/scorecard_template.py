"""
Deal Scorecard template — XLSX renderer.

Single-sheet scorecard with 10 weighted axes. The investor fills in scores
0-10 in column C; weighted total formula in row 13 produces an aggregate.

The "evidence" column auto-populates with a snippet from the matching BP
card so the investor scores against the source material without flipping
windows.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter


# Axes: (label, weight 0-1, evidence sources [(tab, card), ...])
AXES: List[Tuple[str, float, List[Tuple[str, str]]]] = [
    ("Problem severity & urgency", 0.10, [
        ("Problem & Solution", "Problem Statement"),
        ("Executive Summary", "Problem"),
    ]),
    ("Market size & growth", 0.10, [
        ("Market Analysis", "Market Size"),
        ("Market Analysis", "Market Opportunity"),
    ]),
    ("Solution differentiation / moat", 0.12, [
        ("Problem & Solution", "Solution"),
        ("Market Analysis", "Competitive Landscape"),
    ]),
    ("Team fit & track record", 0.12, [
        ("Team", "Founders"),
        ("Team", "Leadership"),
    ]),
    ("Go-to-market clarity", 0.08, [
        ("Go-to-Market", "Strategy"),
        ("Go-to-Market", "Ideal Customer Profile"),
    ]),
    ("Unit economics", 0.10, [
        ("Financials", "Unit Economics"),
        ("Financials", "Revenue Projections"),
    ]),
    ("Traction / proof points", 0.10, [
        ("Go-to-Market", "Traction"),
        ("Executive Summary", "Traction"),
    ]),
    ("Ask reasonableness", 0.08, [
        ("Funding", "Ask"),
        ("Funding Request", "Ask"),
    ]),
    ("Risks honesty & mitigants", 0.10, [
        ("Risks", "Key Risks"),
        ("Risks", "Risk Factors"),
    ]),
    ("Thesis fit", 0.10, []),  # filled by investor against their own thesis
]


def render_scorecard(bp: Dict[str, Any], investor: Optional[Dict[str, Any]] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Scorecard"

    # Header rows
    ws["A1"] = bp.get("title") or "Deal Scorecard"
    ws["A1"].font = Font(name="Calibri", size=14, bold=True)
    ws.merge_cells("A1:E1")

    meta = []
    if bp.get("entrepreneur_name"):
        meta.append(f"Founder: {bp['entrepreneur_name']}")
    if bp.get("company"):
        meta.append(f"Company: {bp['company']}")
    if bp.get("industry"):
        meta.append(f"Industry: {bp['industry']}")
    meta.append(f"Date: {datetime.utcnow():%Y-%m-%d}")
    if investor:
        meta.append(f"Investor: {investor.get('name', '(investor)')}")
    ws["A2"] = " · ".join(meta)
    ws["A2"].font = Font(italic=True, color="555555", size=9)
    ws.merge_cells("A2:E2")

    # Column headers (row 4)
    headers = ["#", "Axis", "Weight", "Score (0-10)", "Evidence"]
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col, value=h)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        cell.fill = PatternFill("solid", fgColor="EEEEEE")

    cards_by_loc = _flatten_cards(bp)

    # Axes (rows 5..14)
    for i, (label, weight, sources) in enumerate(AXES, start=5):
        ws.cell(row=i, column=1, value=i - 4)  # axis number
        ws.cell(row=i, column=2, value=label).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=i, column=3, value=weight).number_format = "0%"
        ws.cell(row=i, column=4, value=None)  # investor fills in
        evidence = _first_match(cards_by_loc, sources) or "(investor to write — no matching card)"
        ev_cell = ws.cell(row=i, column=5, value=_clip(evidence, 600))
        ev_cell.alignment = Alignment(wrap_text=True, vertical="top")

    # Total row (row 15)
    total_row = 5 + len(AXES)
    ws.cell(row=total_row, column=2, value="Weighted total").font = Font(bold=True)
    formula = f"=SUMPRODUCT(C5:C{4+len(AXES)},D5:D{4+len(AXES)})"
    total_cell = ws.cell(row=total_row, column=4, value=formula)
    total_cell.font = Font(bold=True)
    total_cell.fill = PatternFill("solid", fgColor="DDEEDD")
    total_cell.number_format = "0.0"

    # Verdict row (row 16)
    verdict_row = total_row + 1
    ws.cell(row=verdict_row, column=2, value="Verdict (investor to write)").font = Font(italic=True)
    ws.cell(row=verdict_row, column=4, value=None)
    ws.merge_cells(start_row=verdict_row, start_column=4, end_row=verdict_row, end_column=5)

    # Column widths
    widths = [4, 32, 9, 11, 80]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Borders on the data block
    thin = Side(border_style="thin", color="BBBBBB")
    border = Border(top=thin, bottom=thin, left=thin, right=thin)
    for r in range(4, total_row):
        for c in range(1, 6):
            ws.cell(row=r, column=c).border = border

    # Freeze header
    ws.freeze_panes = "A5"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── helpers ────────────────────────────────────────────────────────────


def _flatten_cards(bp: Dict[str, Any]) -> Dict[Tuple[str, str], str]:
    out: Dict[Tuple[str, str], str] = {}
    for tab in bp.get("tabs", []):
        tab_name = (tab.get("name") or "").strip().lower()
        for card in tab.get("cards", []):
            title = (card.get("title") or "").strip().lower()
            content = (card.get("content_md") or "").strip()
            if content:
                out[(tab_name, title)] = content
    return out


def _first_match(
    cards: Dict[Tuple[str, str], str],
    sources: List[Tuple[str, str]],
) -> Optional[str]:
    for tab, card in sources:
        v = cards.get((tab.lower(), card.lower()))
        if v:
            return v
    return None


def _clip(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    return text[:n].rstrip() + "…"
