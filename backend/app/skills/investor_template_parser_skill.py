"""
Investor Template Parser Skill.

Parses an investor-uploaded Excel/Word template into a structured field
list the LLM can map BP content into. Heuristic-based on a common pattern:
labels in column A, fillable cells in adjacent columns.

For v1 we focus on XLSX. Word/PDF methodology docs are passed as raw text
context (no structured field extraction yet; LLM reads them as guidance).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Hint mapping: label keywords → expected data type
_TYPE_HINTS: List[tuple[str, str]] = [
    ("amount", "number"),
    ("price", "number"),
    ("revenue", "number"),
    ("arr", "number"),
    ("mrr", "number"),
    ("loan", "number"),
    ("limit", "number"),
    ("ratio", "percent"),
    ("rate", "percent"),
    ("margin", "percent"),
    ("growth", "percent"),
    ("date", "date"),
    ("year", "year"),
    ("name", "text-short"),
    ("company", "text-short"),
    ("founder", "text-short"),
    ("country", "text-short"),
    ("description", "text-long"),
    ("summary", "text-long"),
    ("rationale", "text-long"),
    ("plan", "text-long"),
]


def _infer_type(label: str) -> str:
    """Heuristic type inference from a field label."""
    if not label:
        return "text-short"
    low = label.lower()
    for needle, t in _TYPE_HINTS:
        if needle in low:
            return t
    return "text-short"


def parse_xlsx_template(path: str, max_rows: int = 200) -> Dict[str, Any]:
    """Parse an XLSX template into `{sheets: [{name, fields: [...]}]}`.

    Heuristic: for each row, if column A contains text and any subsequent
    cell in the same row is empty, treat that empty cell as a fillable
    field with the column-A text as the label. Cells with formulas are
    skipped (preserved as-is).

    Skip rows where the label is empty / numeric / a single character.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("openpyxl is required to parse XLSX templates")

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)

    # data_only=False so we keep formulas as formulas (don't replace them with values)
    wb = load_workbook(p, data_only=False)
    sheets: List[Dict[str, Any]] = []

    for sheet in wb.worksheets:
        fields: List[Dict[str, Any]] = []
        for row in sheet.iter_rows(min_row=1, max_row=max_rows, max_col=12):
            if not row:
                continue
            label_cell = row[0]
            label = label_cell.value
            if not isinstance(label, str):
                continue
            label_clean = label.strip()
            if len(label_clean) < 2:
                continue
            # Find the first empty cell to the right
            for c in row[1:]:
                v = c.value
                # Treat None / empty string / whitespace-only as fillable
                if v is None or (isinstance(v, str) and not v.strip()):
                    fields.append(
                        {
                            "cell": c.coordinate,
                            "label": label_clean,
                            "type": _infer_type(label_clean),
                        }
                    )
                    break
                # Non-empty but not a formula → likely already filled (skip)
                # Formula cells (start with '=') are also skipped — preserved
        if fields:
            sheets.append({"name": sheet.title, "fields": fields})
    return {"sheets": sheets, "total_fields": sum(len(s["fields"]) for s in sheets)}


def parse_template(path: str) -> Dict[str, Any]:
    """Top-level dispatcher. Returns parsed structure or raises."""
    suffix = Path(path).suffix.lower()
    if suffix in (".xlsx", ".xls"):
        return parse_xlsx_template(path)
    raise ValueError(f"Template parser does not yet support {suffix}")


def fill_xlsx_template(
    src_path: str,
    out_path: str,
    fills: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Apply field fills to a copy of the template.

    Args:
        src_path: source template file
        out_path: destination for the filled file
        fills: `{sheet_name: {cell_coord: value}}`

    Returns the list of fills actually written (cells that existed in the
    workbook). Cells that didn't exist or had a formula are skipped and
    NOT included in the returned list.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise RuntimeError("openpyxl is required")

    wb = load_workbook(src_path, data_only=False)
    written: List[Dict[str, Any]] = []
    for sheet_name, cells in fills.items():
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        for coord, value in cells.items():
            try:
                target = ws[coord]
            except (KeyError, ValueError):
                continue
            existing = target.value
            # Don't clobber formulas
            if isinstance(existing, str) and existing.startswith("="):
                continue
            target.value = value
            written.append({"sheet": sheet_name, "cell": coord, "value": value})
    wb.save(out_path)
    return written
