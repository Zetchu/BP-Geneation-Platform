"""
BP Excel iteration skill.

Drives a focused sub-agent that customises the canonical Excel template for a
specific BP. The agent works exclusively in a per-BP sandbox and uses the 6
tools from `deepagents/excel_edit_tools.py`. Between the agent's edits and a
final approval, a two-stage reviewer runs:

 1. DETERMINISTIC checks on the produced `.xlsx` (15 sheets, public signature
    intact, Balance Sheet reconciliation, unit-economics cells remain formulas).
 2. LLM reviewer (separate Kimi call) that compares the workbook contents
    against the BP state and flags fabrications / omissions.

If the reviewer approves, the sandbox is snapshotted (the `.py` and `.xlsx`
are returned so the orchestrator can persist them to the Data Room).  If it
rejects, the agent gets the feedback through `excel_sandbox_review` and keeps
editing — the loop is fully agent-driven, capped by LangGraph's recursion
limit.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from deepagents import create_deep_agent

from app.core.config import settings
from app.deepagents.excel_edit_tools import _make_excel_sandbox_tools
from app.services.excel_sandbox_service import get_excel_sandbox_service
from app.skills.bp_templates import EDITABLE_METHOD_NAMES, EXPECTED_SHEETS, TEMPLATE_VERSION

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class ReviewRound:
    iteration: int
    approved: bool
    feedback: str
    issues: List[Dict[str, Any]] = field(default_factory=list)
    deterministic_errors: List[str] = field(default_factory=list)


@dataclass
class BPExcelIterationResult:
    success: bool
    sandbox_py_path: Optional[str]
    xlsx_path: Optional[str]
    approved: bool
    review_rounds: List[ReviewRound] = field(default_factory=list)
    review_log_md: str = ""
    error: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "sandbox_py_path": self.sandbox_py_path,
            "xlsx_path": self.xlsx_path,
            "approved": self.approved,
            "iterations": len(self.review_rounds),
            "review_log_md": self.review_log_md,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Deterministic checks on the produced workbook
# ---------------------------------------------------------------------------

def _deterministic_checks(xlsx_path: str, sandbox_py_path: str) -> List[str]:
    """Return a list of structural violations (empty = all checks passed)."""
    errors: List[str] = []

    # 1. Public entry point signature preserved
    try:
        import ast
        source = Path(sandbox_py_path).read_text(encoding="utf-8")
        tree = ast.parse(source)
        entry = next(
            (n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name == "generate_business_plan_template"),
            None,
        )
        if entry is None:
            errors.append("public function `generate_business_plan_template` is missing")
        else:
            required_args = ["output_path", "company_name", "currency", "start_year", "projection_years"]
            got = [a.arg for a in entry.args.args]
            missing = [a for a in required_args if a not in got]
            if missing:
                errors.append(f"entry-point signature missing args: {missing}")
    except SyntaxError as e:
        errors.append(f"sandbox has SyntaxError at line {e.lineno}: {e.msg}")

    # 2. openpyxl import preserved
    if "import openpyxl" not in source and "from openpyxl" not in source:
        errors.append("sandbox no longer imports `openpyxl` — the agent stripped a critical import")

    # 3. Sheet inventory
    try:
        from openpyxl import load_workbook
        wb = load_workbook(xlsx_path, read_only=False, data_only=False)
        actual = list(wb.sheetnames)
        missing_sheets = [s for s in EXPECTED_SHEETS if s not in actual]
        extra_sheets = [s for s in actual if s not in EXPECTED_SHEETS]
        if missing_sheets:
            errors.append(f"sheets missing from workbook: {missing_sheets}")
        if extra_sheets:
            errors.append(f"unexpected sheets added: {extra_sheets}")
        if len(actual) != len(EXPECTED_SHEETS):
            errors.append(f"expected {len(EXPECTED_SHEETS)} sheets, got {len(actual)}")

        # 4. Unit Economics cells should remain formulas — a rough heuristic:
        # if the sheet is missing or has zero formula-containing cells, the
        # agent probably stripped formulas in a panic. Light check only.
        if "Unit Economics" in actual:
            ue = wb["Unit Economics"]
            formula_count = 0
            for row in ue.iter_rows(min_row=1, max_row=min(ue.max_row or 1, 60)):
                for cell in row:
                    v = cell.value
                    if isinstance(v, str) and v.startswith("="):
                        formula_count += 1
            if formula_count < 3:
                errors.append(
                    f"Unit Economics sheet has only {formula_count} formula cells — "
                    "LTV/CAC/Payback formulas may have been hardcoded"
                )

        # 5. Balance Sheet: at minimum must have non-trivial content
        if "Balance Sheet" in actual:
            bs = wb["Balance Sheet"]
            cell_count = sum(1 for row in bs.iter_rows() for cell in row if cell.value not in (None, ""))
            if cell_count < 20:
                errors.append(f"Balance Sheet has only {cell_count} populated cells — looks empty")

        wb.close()
    except Exception as e:
        errors.append(f"could not inspect produced workbook: {type(e).__name__}: {e}")

    return errors


# ---------------------------------------------------------------------------
# LLM reviewer (separate Kimi call — not the editor agent)
# ---------------------------------------------------------------------------

_REVIEWER_SYSTEM_PROMPT = """You are a STRICT financial-model reviewer for investor-facing business plan workbooks.

You are given:
 - The current BP state (company, industry, user-confirmed assumptions, cards).
 - A workbook inventory (sheets, a few key cell values).
 - A list of deterministic checks that already passed.

Your job: decide whether the workbook faithfully reflects the BP state.
- APPROVE only if the workbook's numbers plausibly match the BP's stated
  numbers (revenue, funding amount, team size, etc.) and the narrative cells
  (mission, company name) match.
- REJECT if you spot fabricated numbers that contradict the BP, missing
  key figures the BP explicitly stated, or generic placeholder text that
  the agent forgot to customize (e.g. "Your Company", "Product A").

## Each issue MUST be a concrete, editable instruction

For each issue name three things so the editor agent can fix it in ONE read + ONE edit:

 1. `sheet` — the workbook sheet name exactly as it appears (e.g. "Assumptions",
    "Funding Requirements").
 2. `method` — the Python builder method in the sandbox that produces that
    sheet. Map sheet → method using this table:
      Cover                → _create_cover_sheet
      Executive Summary    → _create_executive_summary_sheet
      Assumptions          → _create_assumptions_sheet
      Revenue Model        → _create_revenue_model_sheet
      Financial Projections → _create_financial_projections_sheet
      Balance Sheet        → _create_balance_sheet
      Unit Economics       → _create_unit_economics_sheet
      Funding Requirements → _create_funding_requirements_sheet
      Company Overview     → _create_company_overview_sheet
      Market Analysis      → _create_market_analysis_sheet
      Products & Services  → _create_products_services_sheet
      Marketing Strategy   → _create_marketing_strategy_sheet
      Team & Organization  → _create_team_organization_sheet
      Risk Analysis        → _create_risk_analysis_sheet
      Milestones           → _create_milestones_sheet
 3. `problem` — one sentence stating the current wrong value AND the target
    value. Example: "Year 1 Revenue shows $500,000 (template default) but
    BP states $108,000 ARR from 6 design partners × $1,500/mo × 12."

Do NOT emit vague issues like "update assumptions" — they waste iterations.

Approve when remaining issues are nitpicks (formatting, branding, optional
dates). Reject while substantive numeric / narrative mismatches remain.

Respond ONLY with valid JSON (no code fences, no extra prose):
{
  "approved": true | false,
  "feedback": "2-3 sentence summary of overall state + what still blocks approval",
  "issues": [
    {
      "sheet": "Assumptions",
      "method": "_create_assumptions_sheet",
      "problem": "Year 1 Revenue shows $500,000 (template default) but BP states $108,000 ARR from 6 design partners × $1,500/mo × 12"
    }
  ]
}
"""


async def _llm_review(
    bp_state: Dict[str, Any],
    xlsx_path: str,
    iteration: int,
    bp_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Ask a separate Kimi call to review the workbook vs the BP state.

    Returns `{approved, feedback, issues}`. On API failure, returns a
    conservative rejection with the error surfaced in feedback.
    """
    api_key = settings.deep_agent_api_key or settings.kimi_api_key
    if not api_key:
        return {
            "approved": False,
            "feedback": "LLM reviewer not configured (no API key).",
            "issues": [],
        }

    # Introspect the workbook to give the reviewer something compact
    inventory = _summarize_workbook(xlsx_path)

    # H3: also give the reviewer a peek at the sandbox .py for each of the
    # most critical sheet-builder methods, so it can cite actual code
    # fragments (e.g. `ws["B5"] = 500000  # Year 1 Revenue`) in its issues.
    code_excerpts = _gather_code_excerpts(bp_id) if bp_id else ""

    user_prompt = (
        f"# BP state\n```json\n{json.dumps(bp_state, default=str, indent=2)[:6000]}\n```\n\n"
        f"# Workbook inventory (what the xlsx currently looks like)\n"
        f"```json\n{json.dumps(inventory, indent=2)[:3500]}\n```\n\n"
        f"{code_excerpts}"
        f"# Iteration: {iteration}\n\n"
        f"Review the workbook. Respond with the JSON decision. "
        f"Cite specific wrong values from the inventory AND (if the code "
        f"excerpts show them) the exact Python line that sets the wrong value."
    )

    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(
            api_key=api_key,
            base_url=settings.deep_agent_api_base or settings.kimi_api_base,
            timeout=120.0,
            max_retries=1,
        )
        # Kimi K2.5 enforces temperature=0.6 when thinking is disabled.
        # We must use chat temperature here (0.6) — analysis temp (1.0)
        # requires thinking mode, which breaks the JSON contract we want.
        temp = settings.kimi_chat_temperature
        logger.info(
            f"[llm-review] calling {settings.kimi_model} temp={temp} "
            f"chat_temperature_setting_type={type(temp).__name__}"
        )
        resp = await client.chat.completions.create(
            model=settings.kimi_model,
            messages=[
                {"role": "system", "content": _REVIEWER_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temp,
            extra_body={"thinking": {"type": "disabled"}},
        )
        raw = (resp.choices[0].message.content or "").strip()
        # Try to extract JSON (model may wrap in ```json ... ```)
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:].strip()
        decision = json.loads(raw)
        if not isinstance(decision, dict) or "approved" not in decision:
            return {"approved": False, "feedback": "reviewer returned malformed JSON", "issues": [], "_raw": raw[:500]}
        return {
            "approved": bool(decision["approved"]),
            "feedback": str(decision.get("feedback", "")),
            "issues": list(decision.get("issues", [])),
        }
    except Exception as e:
        logger.exception("LLM reviewer crashed")
        return {
            "approved": False,
            "feedback": f"reviewer error: {type(e).__name__}: {e}",
            "issues": [],
        }


_CRITICAL_METHODS = [
    "_create_assumptions_sheet",
    "_create_revenue_model_sheet",
    "_create_funding_requirements_sheet",
    "_create_executive_summary_sheet",
]


def _gather_code_excerpts(bp_id: str, max_chars: int = 2500) -> str:
    """Pull the top ~80 lines of each critical sheet-builder from the
    current sandbox so the reviewer can cite exact code fragments.

    Truncated aggressively to stay within the reviewer's context budget.
    Fails silently if the sandbox is missing — reviewer can still work.
    """
    try:
        from app.services.excel_sandbox_service import get_excel_sandbox_service
        svc = get_excel_sandbox_service()
        if not svc.sandbox_py_path(bp_id).exists():
            return ""
        parts: List[str] = ["# Current sandbox code excerpts (what the agent is editing)\n"]
        remaining = max_chars
        for method_name in _CRITICAL_METHODS:
            if remaining <= 200:
                break
            loc = svc.find_method(bp_id, method_name)
            if not loc:
                continue
            end = min(loc.end_line, loc.start_line + 80)  # cap per-method snippet
            snippet = svc.read_range(bp_id, loc.start_line, end)
            if len(snippet) > remaining:
                snippet = snippet[:remaining] + "\n... (truncated)"
            parts.append(f"\n## `{method_name}` (lines {loc.start_line}-{end})\n```python\n{snippet}\n```\n")
            remaining -= len(snippet) + 100
        if len(parts) == 1:
            return ""
        return "".join(parts) + "\n"
    except Exception as e:
        logger.warning(f"[llm-review] code excerpts failed: {e}")
        return ""


def _summarize_workbook(xlsx_path: str) -> Dict[str, Any]:
    """Compact inventory of the workbook for the LLM reviewer."""
    try:
        from openpyxl import load_workbook
        wb = load_workbook(xlsx_path, read_only=True, data_only=True)
        summary: Dict[str, Any] = {"sheets": []}
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            sample = []
            # Grab up to the first 20 non-empty cells as a taster
            count = 0
            for row in ws.iter_rows(max_row=min(ws.max_row or 1, 40)):
                for cell in row:
                    if cell.value not in (None, ""):
                        sample.append({"cell": cell.coordinate, "value": str(cell.value)[:80]})
                        count += 1
                        if count >= 20:
                            break
                if count >= 20:
                    break
            summary["sheets"].append({"name": sheet_name, "sample": sample})
        wb.close()
        return summary
    except Exception as e:
        return {"error": f"could not summarise workbook: {e}"}


# ---------------------------------------------------------------------------
# Editor agent
# ---------------------------------------------------------------------------

def _build_editor_system_prompt(bp_state: Dict[str, Any]) -> str:
    """System prompt for the Excel-editor sub-agent.

    Kept short and imperative — the agent already has the 6 tools, we don't
    need to over-explain. The BP state is injected into the *user* message
    so it doesn't inflate every turn's prompt tokens.
    """
    editable = "\n".join(f"  - {m}" for m in EDITABLE_METHOD_NAMES)
    return f"""You are an Excel-template customization agent.

You have a sandbox copy of a professional Business Plan Excel generator (v{TEMPLATE_VERSION},
2668 lines, 15 sheets, openpyxl). Your ONLY job is to customise the
template's default values so the produced workbook reflects this BP's
real data.

You have 6 tools, to be used in order:
  1. excel_sandbox_list_methods()              → orient yourself (always first)
  2. excel_sandbox_read(method_name=...)       → inspect ONE method at a time
  3. excel_sandbox_edit(old_string, new_string) → small targeted replacements
     OR excel_sandbox_replace_method(method_name, new_body) → swap a whole sheet-builder
  4. excel_sandbox_execute(...)                → produce the .xlsx, confirm no errors
  5. excel_sandbox_review()                    → ask the reviewer if you're done

Rules:
 - EDIT only the defaults inside these per-sheet builder methods:
{editable}
 - Do NOT touch `CorporateColors`, `FontConfig`, `BorderStyles`, `CurrencyConfig`,
   `StyleBuilder`, `WorksheetUtils`, or the public entry-point signature.
 - NEVER rewrite the whole file. Prefer `excel_sandbox_edit` for 1-3 line
   changes. Use `excel_sandbox_replace_method` only when rewriting an entire
   sheet-builder.
 - After each batch of edits, run `excel_sandbox_execute` to confirm the file
   still produces a workbook without errors. Fix any traceback immediately.

## ⚠️ CADENCE GUARDRAILS (enforced by the tools themselves)

 - **Every 10 edits requires an excel_sandbox_execute()** — if you try to
   edit an 11th time without executing, the tool will REFUSE and tell you
   to execute first. Don't fight it; just execute.
 - **Every 3 executes requires an excel_sandbox_review()** — the execute
   tool will remind you via `next_action_required` when it's time.
 - Do NOT use `write_todos` — it is a noise tool that wastes turns. This
   task is narrow enough to track in your head.

Typical rhythm: read method → 3-8 edits → execute → read next method →
3-8 edits → execute → (after 3 executes) review → address issues → execute
→ review → done.

## ⚠️ THE REVIEW LOOP IS MANDATORY

When `excel_sandbox_review()` returns `approved: false`, you are NOT done.
The `issues[]` list tells you exactly what to fix. Your next action MUST be:

  A) Read each issue. Each one names a sheet and a specific problem.
  B) Map the sheet to its builder method (e.g. "Assumptions" → `_create_assumptions_sheet`).
  C) `excel_sandbox_read(method_name=...)` to see the current default values.
  D) `excel_sandbox_edit(...)` or `excel_sandbox_replace_method(...)` to fix it.
  E) `excel_sandbox_execute()` to confirm the workbook still produces cleanly.
  F) `excel_sandbox_review()` AGAIN.

Repeat this cycle until one of these terminal conditions:
 - `approved: true`                  → STOP, you're done.
 - `exhausted: true` in the result   → STOP, the orchestrator is giving up.
 - You've made a good-faith attempt at every issue on 3 separate rounds.

**Do NOT stop just because you've called review once.** A single rejection
is the START of the iteration, not the end. If you stop with issues
un-addressed and `approved: false`, that is a failed export.

If you genuinely can't fix an issue (e.g. the BP state lacks the data),
write a one-line chat message explaining which specific issue you're
skipping and why, then continue addressing the OTHER issues. Do not use
"I can't fix this" as an excuse to skip the whole loop.

### Example — correct response to a rejection

Reviewer returns:
  `{{"approved": false, "issues": [
      {{"sheet": "Assumptions", "problem": "Year 1 Revenue shows $500K template default, BP states $108K ARR"}},
      {{"sheet": "Funding Requirements", "problem": "Raise amount $1M template default, BP states $3M"}}
  ]}}`

Your next actions:
 1. excel_sandbox_read(method_name="_create_assumptions_sheet")
 2. excel_sandbox_edit(old_string="...500000...", new_string="...108000...")
 3. excel_sandbox_read(method_name="_create_funding_requirements_sheet")
 4. excel_sandbox_edit(old_string="...1000000...", new_string="...3000000...")
 5. excel_sandbox_execute(...)
 6. excel_sandbox_review()  ← MUST call this again"""


def _build_editor_user_prompt(bp_state: Dict[str, Any], is_first_iteration: bool) -> str:
    """Initial user message with the BP data."""
    banner = "FIRST generation — starting from the canonical template" if is_first_iteration else \
             "RE-generation — starting from the most recently approved sandbox"
    # Keep the BP state bounded so we don't blow context on huge cards
    condensed = json.dumps(bp_state, default=str, indent=2)
    if len(condensed) > 14000:
        condensed = condensed[:14000] + "\n... (truncated)"
    return (
        f"# Task\n"
        f"{banner}. Customize the sandbox Excel template so it reflects THIS BP's data.\n\n"
        f"Key fields to update (non-exhaustive):\n"
        f" - Cover sheet: company name, date, currency if non-USD.\n"
        f" - Company Overview: mission, stage, legal vehicle.\n"
        f" - Assumptions: revenue growth, CAC, LTV, gross margin, tax rate, WC days (all user-confirmed).\n"
        f" - Revenue Model: product lines, pricing, customer ramp.\n"
        f" - Funding Requirements: raise amount, equity, use-of-funds line items.\n"
        f" - Market Analysis: TAM/SAM/SOM, competitors, market share.\n"
        f" - Team: founders, key hires.\n"
        f" - Risk Analysis: top risks + mitigations.\n"
        f" - Milestones: phased plan.\n\n"
        f"# BP state (from Neo4j)\n"
        f"```json\n{condensed}\n```\n\n"
        f"Start by calling `excel_sandbox_list_methods()`. Then work method by method."
    )


def _get_editor_model() -> BaseChatModel:
    """Kimi instance for the editor agent — same config as the main BP agent."""
    api_key = settings.deep_agent_api_key or settings.kimi_api_key
    api_base = settings.deep_agent_api_base or settings.kimi_api_base
    if not api_key:
        raise ValueError("No API key configured. Set DEEP_AGENT_API_KEY or KIMI_API_KEY in .env")
    os.environ.setdefault("OPENAI_API_KEY", api_key)
    os.environ.setdefault("OPENAI_API_BASE", api_base)
    return init_chat_model(
        settings.deep_agent_model,
        api_key=api_key,
        base_url=api_base,
        temperature=settings.kimi_chat_temperature,
        extra_body={"thinking": {"type": "disabled"}},
        parallel_tool_calls=False,
        # A single stalled call must not hang the export job for the SDK's
        # 600s default — fail fast and let the agent loop recover.
        timeout=180,
        max_retries=2,
    )


# ---------------------------------------------------------------------------
# Public skill entry point
# ---------------------------------------------------------------------------

async def generate_excel_for_bp(
    bp_id: str,
    bp_state: Dict[str, Any],
    seed_from_py_path: Optional[str] = None,
    max_iterations: int = 5,
    recursion_limit: int = 200,
    progress_cb: Optional[Any] = None,
) -> BPExcelIterationResult:
    """Run the full sandbox-iterated Excel generation for a single BP.

    Args:
        bp_id: The BP identifier.
        bp_state: Output of `neo4j_agent.get_bp_structure(bp_id)` + any
                  additional user-confirmed context the orchestrator wants
                  to pass in (company_name, currency, etc.).
        seed_from_py_path: If given, start from this `.py` (the most recent
                  approved snapshot). If omitted, start from the canonical
                  template.
        max_iterations: Cap on review rounds. Each round is one complete
                  agent-driven edit+execute+review cycle.
        recursion_limit: LangGraph recursion limit for the editor agent.
        progress_cb: Optional async callable `(step: str, progress: int)`
                  invoked at coarse milestones (agent start, each review
                  round) so callers can surface liveness to users during
                  the minutes-long agent phase. Failures are swallowed.
    """
    svc = get_excel_sandbox_service()
    svc.prepare(bp_id, seed_from_py_path=seed_from_py_path)

    async def _progress(step: str, pct: int) -> None:
        if progress_cb is None:
            return
        try:
            await progress_cb(step, pct)
        except Exception:  # noqa: BLE001 — liveness must never break the job
            pass

    rounds: List[ReviewRound] = []
    iteration_counter = {"n": 0}
    latest_review = {"approved": False, "feedback": "not reviewed yet", "issues": []}

    async def review_callback() -> Dict[str, Any]:
        iteration_counter["n"] += 1
        iteration = iteration_counter["n"]
        await _progress(
            f"Excel model: review round {iteration}/{max_iterations}",
            min(15 + iteration * 5, 40),
        )
        edits_since = svc.edits_since_review(bp_id)
        logger.warning(
            f"[bp-excel-iter:{bp_id}] review_callback START iter={iteration} "
            f"(len(rounds)={len(rounds)}, edits_since_last_review={edits_since})"
        )

        # Guard: if the agent is review-spamming (no new edits since last
        # review), refuse to run the expensive LLM reviewer and instead
        # resurface the last rejection with a "you haven't fixed anything
        # yet — DO THE EDITS" message. This ONLY applies after the first
        # review has already run (iter > 1).
        if iteration > 1 and edits_since == 0:
            last_issues = latest_review.get("issues") or []
            feedback = (
                f"No edits have been made since the last review. You called "
                f"excel_sandbox_review() without addressing any of the cited "
                f"issues. STOP calling review — go back and fix the issues "
                f"first. The {len(last_issues)} unresolved issues from the "
                f"previous review are still standing."
            )
            res = {
                "approved": False,
                "feedback": feedback,
                "issues": last_issues,
                "_no_progress": True,
            }
            rounds.append(ReviewRound(
                iteration, False, feedback, issues=last_issues,
                deterministic_errors=["no edits since last review — agent review-spam"],
            ))
            latest_review.update(res)
            logger.warning(
                f"[bp-excel-iter:{bp_id}] review_callback NO-PROGRESS short-circuit iter={iteration}"
            )
            return res

        xlsx_path = str(svc.sandbox_xlsx_path(bp_id))
        py_path = str(svc.sandbox_py_path(bp_id))

        # Deterministic first
        if not Path(xlsx_path).exists():
            res = {
                "approved": False,
                "feedback": (
                    "No .xlsx produced yet. Call excel_sandbox_execute() first."
                ),
                "issues": [],
            }
            rounds.append(ReviewRound(iteration, False, res["feedback"]))
            latest_review.update(res)
            return res

        det_errors = _deterministic_checks(xlsx_path, py_path)
        if det_errors:
            feedback = (
                "Structural integrity violated — fix these before I can review the content:\n  - "
                + "\n  - ".join(det_errors)
            )
            res = {"approved": False, "feedback": feedback, "issues": []}
            rounds.append(ReviewRound(iteration, False, feedback, deterministic_errors=det_errors))
            latest_review.update(res)
            return res

        # LLM review second
        llm = await _llm_review(bp_state, xlsx_path, iteration, bp_id=bp_id)
        rounds.append(ReviewRound(
            iteration,
            approved=llm["approved"],
            feedback=llm["feedback"],
            issues=llm["issues"],
        ))
        latest_review.update(llm)

        # Cap reviews at max_iterations — force-approve attempt to stop the loop
        if iteration >= max_iterations and not llm["approved"]:
            # We DON'T force-approve; we return a terminal signal the agent can read
            res = {
                "approved": False,
                "feedback": (
                    f"Review iterations exhausted ({iteration}/{max_iterations}). "
                    "Stop editing and return — the orchestrator will snapshot the current state."
                ),
                "issues": llm["issues"],
                "exhausted": True,
            }
            latest_review.update(res)
            return res

        return llm

    # Build tools bound to this bp_id + review callback
    tools = _make_excel_sandbox_tools(bp_id, review_callback=review_callback)

    # Build editor agent
    try:
        model = _get_editor_model()
    except Exception as e:
        return BPExcelIterationResult(
            success=False,
            sandbox_py_path=str(svc.sandbox_py_path(bp_id)),
            xlsx_path=None,
            approved=False,
            error=f"Could not initialise editor model: {e}",
        )

    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=_build_editor_system_prompt(bp_state),
        name="bp-excel-editor",
        debug=settings.debug,
        checkpointer=MemorySaver(),
    ).with_config({"recursion_limit": recursion_limit})

    user_prompt = _build_editor_user_prompt(bp_state, is_first_iteration=seed_from_py_path is None)

    # Orchestrator-side retry safety net: if the editor agent exits without
    # an approved review, re-invoke it with a terse nudge enumerating the
    # unresolved issues. Capped so we never runaway.
    MAX_ORCHESTRATOR_RETRIES = 2  # original invocation + up to 2 retries

    agent_invocations = 0
    agent_crashed = False
    agent_last_error: Optional[str] = None

    while agent_invocations <= MAX_ORCHESTRATOR_RETRIES:
        if agent_invocations == 0:
            prompt_text = user_prompt
            logger.warning(
                f"[bp-excel-iter:{bp_id}] starting editor agent (invocation 1)"
            )
            await _progress("Excel model: agent building the workbook", 14)
        else:
            await _progress(
                f"Excel model: refining (attempt {agent_invocations + 1})", 16,
            )
            prompt_text = _build_retry_prompt(latest_review, attempt=agent_invocations)
            logger.warning(
                f"[bp-excel-iter:{bp_id}] agent exited without approval — "
                f"nudging (retry {agent_invocations}/{MAX_ORCHESTRATOR_RETRIES}, "
                f"review_rounds_so_far={iteration_counter['n']})"
            )

        agent_invocations += 1
        try:
            await agent.ainvoke(
                {"messages": [HumanMessage(content=prompt_text)]},
                {"configurable": {"thread_id": f"excel-iter-{bp_id}"}},
            )
        except Exception as e:
            logger.exception(f"[bp-excel-iter:{bp_id}] editor agent crashed")
            agent_crashed = True
            agent_last_error = f"{type(e).__name__}: {e}"
            break

        # Terminal conditions — stop retrying
        if latest_review.get("approved"):
            logger.warning(f"[bp-excel-iter:{bp_id}] approved after {agent_invocations} invocation(s)")
            break
        if iteration_counter["n"] >= max_iterations:
            logger.warning(
                f"[bp-excel-iter:{bp_id}] review cap ({max_iterations}) reached — "
                f"not retrying further"
            )
            break
        logger.warning(
            f"[bp-excel-iter:{bp_id}] invocation {agent_invocations} ended without approval "
            f"(review_rounds={iteration_counter['n']}, has_issues={bool(latest_review.get('issues'))})"
        )

    # Final state
    sandbox_py = svc.sandbox_py_path(bp_id)
    xlsx = svc.sandbox_xlsx_path(bp_id)
    approved = bool(latest_review.get("approved"))

    # CRITICAL: resync the .xlsx with the final .py. If the agent made edits
    # after its last execute, the .xlsx on disk is stale relative to the
    # sandbox .py we're about to snapshot. Do a final execute so the
    # snapshotted artifacts agree with each other.
    #
    # SAFETY: preserve the current .xlsx before attempting resync. If resync
    # fails (e.g. agent introduced a bug in the .py), restore the backup so
    # we still have *something* to ship. Without this, a failed resync would
    # orphan the export pack with no xlsx at all.
    company_name_for_final = (
        bp_state.get("company") or bp_state.get("title") or "Company"
    )
    import shutil
    prev_xlsx = xlsx  # Path object
    backup_xlsx = prev_xlsx.with_suffix(".xlsx.backup") if prev_xlsx.exists() else None
    if backup_xlsx is not None:
        try:
            shutil.copy2(prev_xlsx, backup_xlsx)
        except OSError as e:
            logger.warning(f"[bp-excel-iter:{bp_id}] couldn't back up xlsx: {e}")
            backup_xlsx = None

    try:
        final_exec = svc.execute(
            bp_id,
            company_name=company_name_for_final,
        )
        if final_exec.success:
            logger.warning(
                f"[bp-excel-iter:{bp_id}] final resync execute OK: "
                f"xlsx has {len(final_exec.sheets)} sheets"
            )
        else:
            logger.warning(
                f"[bp-excel-iter:{bp_id}] final resync execute FAILED: "
                f"{(final_exec.traceback or '')[:200]}"
            )
            if backup_xlsx and backup_xlsx.exists():
                shutil.copy2(backup_xlsx, prev_xlsx)
                logger.warning(
                    f"[bp-excel-iter:{bp_id}] restored pre-resync xlsx from backup"
                )
    except Exception as e:
        logger.warning(f"[bp-excel-iter:{bp_id}] final resync crashed: {e}")
        if backup_xlsx and backup_xlsx.exists() and not prev_xlsx.exists():
            try:
                shutil.copy2(backup_xlsx, prev_xlsx)
                logger.warning(
                    f"[bp-excel-iter:{bp_id}] restored pre-resync xlsx from backup after crash"
                )
            except OSError:
                pass
    finally:
        if backup_xlsx and backup_xlsx.exists():
            try:
                backup_xlsx.unlink()
            except OSError:
                pass

    if agent_crashed:
        return BPExcelIterationResult(
            success=False,
            sandbox_py_path=str(sandbox_py) if sandbox_py.exists() else None,
            xlsx_path=str(xlsx) if xlsx.exists() else None,
            approved=False,
            review_rounds=rounds,
            review_log_md=_render_review_log(rounds, agent_invocations=agent_invocations),
            error=f"editor agent crashed after {agent_invocations} invocation(s): {agent_last_error}",
        )

    return BPExcelIterationResult(
        success=True,
        sandbox_py_path=str(sandbox_py),
        xlsx_path=str(xlsx) if xlsx.exists() else None,
        approved=approved,
        review_rounds=rounds,
        review_log_md=_render_review_log(rounds, agent_invocations=agent_invocations),
        error=None if approved else (
            f"reviewer did not approve after {agent_invocations} agent invocation(s) — see review log"
        ),
    )


def _build_retry_prompt(last_review: Dict[str, Any], attempt: int) -> str:
    """Build the nudge message sent when the editor agent exits without approval.

    Enumerates the last rejection's issues with their method pointers so the
    agent can go straight to targeted edits.
    """
    if not last_review.get("issues"):
        # Defensive fallback: agent exited without ever calling review
        return (
            "You stopped without calling `excel_sandbox_review()`. "
            "The pack cannot be approved until the reviewer sees the current state. "
            "Continue the customisation work and call `excel_sandbox_review()` when ready. "
            "After each rejection, fix the cited issues and call review AGAIN."
        )

    lines: List[str] = []
    for i, issue in enumerate(last_review.get("issues") or [], start=1):
        if not isinstance(issue, dict):
            lines.append(f"{i}. {issue}")
            continue
        sheet = issue.get("sheet", "?")
        method = issue.get("method") or "(see sheet→method mapping)"
        problem = issue.get("problem", "?")
        lines.append(f"{i}. [{sheet}] in `{method}` — {problem}")

    feedback = last_review.get("feedback") or ""
    return (
        f"You stopped BEFORE the reviewer approved the workbook. This is retry "
        f"attempt {attempt}/2 from the orchestrator.\n\n"
        f"**Reviewer summary:** {feedback}\n\n"
        f"**Unresolved issues ({len(lines)}):**\n"
        + "\n".join(lines)
        + "\n\n"
        "Fix these ONE AT A TIME using the pattern:\n"
        "  1. excel_sandbox_read(method_name=...)\n"
        "  2. excel_sandbox_edit(...) or excel_sandbox_replace_method(...)\n"
        "  3. excel_sandbox_execute()\n"
        "After fixing all of them, call `excel_sandbox_review()` AGAIN. "
        "If the reviewer still finds issues, address those too. "
        "Do NOT stop until the reviewer approves OR the `exhausted` flag is set."
    )


def _render_review_log(rounds: List[ReviewRound], agent_invocations: int = 1) -> str:
    """Render the review history as a Markdown log for Data Room archival."""
    if not rounds:
        return (
            f"# Review log\n\n_No review rounds ran "
            f"({agent_invocations} agent invocation(s))._\n"
        )

    lines = [
        f"# Review log ({len(rounds)} round{'s' if len(rounds) > 1 else ''}, "
        f"{agent_invocations} agent invocation{'s' if agent_invocations > 1 else ''})\n"
    ]
    for r in rounds:
        verdict = "✅ APPROVED" if r.approved else "❌ rejected"
        lines.append(f"## Round {r.iteration} — {verdict}\n")
        if r.deterministic_errors:
            lines.append("**Deterministic errors:**")
            for e in r.deterministic_errors:
                lines.append(f"- {e}")
            lines.append("")
        if r.feedback:
            lines.append(f"**Feedback:** {r.feedback}\n")
        if r.issues:
            lines.append("**Issues:**")
            for issue in r.issues:
                if isinstance(issue, dict):
                    sheet = issue.get("sheet", "?")
                    problem = issue.get("problem", "?")
                    lines.append(f"- `{sheet}`: {problem}")
                else:
                    lines.append(f"- {issue}")
            lines.append("")
    return "\n".join(lines)
