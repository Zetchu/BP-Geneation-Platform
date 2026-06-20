"""
Investor templates library — deterministic renderers that turn a BP
structure into an investor-side deliverable (memo DOCX, scorecard XLSX, …).

v1 ships two:
  - `memo_template.render_memo` → one-page investment memo DOCX
  - `scorecard_template.render_scorecard` → deal scorecard XLSX

DCF + sensitivity is plan-listed for v1 but deferred — financial templates
need real care to avoid garbage-in-garbage-out, and the LLM-generated memo
already covers the "I want a quick angle on this BP" use-case.
"""

from app.skills.investor_templates.memo_template import render_memo
from app.skills.investor_templates.scorecard_template import render_scorecard


# Registry: { template_id: {label, render_fn, output_extension} }
TEMPLATES = {
    "memo": {
        "label": "Investment Memo",
        "description": (
            "One-page narrative memo — Snapshot, Problem & Market, Solution & "
            "Moat, Team, Traction, Ask, Risks, Recommendation. Output: .docx"
        ),
        "render_fn": render_memo,
        "extension": "docx",
        "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    "scorecard": {
        "label": "Deal Scorecard",
        "description": (
            "Single-sheet weighted scorecard across 10 axes (problem, market, "
            "moat, team, GTM, unit economics, traction, ask, risks, fit). "
            "Output: .xlsx"
        ),
        "render_fn": render_scorecard,
        "extension": "xlsx",
        "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    },
}

__all__ = ["TEMPLATES", "render_memo", "render_scorecard"]
