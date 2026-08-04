"""
LangChain @tool wrappers around the Excel sandbox service.

These tools are given to the agent ONLY during the sandbox-iterated Excel
generation flow (`bp_excel_iteration_skill`). They are NOT in the default
agent toolbelt — keeping them out of normal chat conversations prevents the
agent from accidentally touching the sandbox outside an export job.

The agent's per-iteration workflow:

    1. excel_sandbox_list_methods()          → see the structure
    2. excel_sandbox_read(method_name=...)   → inspect specific sheet builder
    3. excel_sandbox_edit(...)               → small targeted replacements
       or excel_sandbox_replace_method(...)  → larger swaps of a single sheet
    4. excel_sandbox_execute(...)            → produce a workbook, confirm no errors
    5. excel_sandbox_review()                → delegate to the review loop

There is NO `write_file`-style tool — the agent cannot rewrite the whole
sandbox. This is intentional for token economy and template integrity.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import List, Optional

from langchain_core.tools import tool

from app.services.excel_sandbox_service import get_excel_sandbox_service

logger = logging.getLogger(__name__)


def _make_excel_sandbox_tools(
    bp_id: str,
    review_callback=None,
) -> List:
    """Return the five-tool sandbox toolbelt bound to one BP.

    Args:
        bp_id: The business plan the sandbox belongs to.
        review_callback: Optional async callable `() -> dict` that runs the
            deterministic + LLM review and returns `{approved, feedback,
            issues}`. Supplied by the iteration skill. If omitted, the
            `excel_sandbox_review` tool returns a stub so the agent knows
            reviews aren't configured yet (useful during dev / tests).
    """
    svc = get_excel_sandbox_service()

    @tool
    def excel_sandbox_list_methods() -> str:
        """List every function / class-method in the sandbox with its line range.

        Returns a compact JSON array ordered by appearance. Use this BEFORE
        any read or edit — it's the cheapest way to orient yourself in the
        2600-line template.
        """
        try:
            methods = svc.list_methods(bp_id)
            rows = [m.as_dict() for m in methods]
            return json.dumps(rows, indent=2)
        except FileNotFoundError:
            return "ERROR: sandbox not prepared. The iteration skill should have called prepare() first."
        except Exception as e:
            logger.exception("list_methods failed")
            return f"ERROR: {type(e).__name__}: {e}"

    @tool
    def excel_sandbox_read(
        method_name: Optional[str] = None,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> str:
        """Read the sandbox `.py` with line numbers.

        Preferred modes (cheapest first):
         - `method_name="_create_assumptions_sheet"` → just that method body.
         - `start_line=533, end_line=560` → a specific window.
         - no args → the FULL file (expensive, emits a cost warning).

        Args:
            method_name: Method short name (`_create_X_sheet`) or full
                `Class.method`. Returns None if not found.
            start_line: 1-indexed inclusive start of the range.
            end_line: 1-indexed inclusive end of the range.
        """
        try:
            if method_name:
                body = svc.read_method(bp_id, method_name)
                if body is None:
                    return f"ERROR: method '{method_name}' not found. Call excel_sandbox_list_methods() to see valid names."
                return body
            if start_line is not None and end_line is not None:
                return svc.read_range(bp_id, int(start_line), int(end_line))
            # Full-file read — warn the agent.
            source = svc.read_full(bp_id)
            header = (
                f"# ⚠️ Full-file read ({source.count(chr(10)) + 1} lines). "
                f"Prefer method_name= or start_line+end_line for cheaper reads.\n"
            )
            numbered = "\n".join(f"{i + 1:5d}  {line}" for i, line in enumerate(source.splitlines()))
            return header + numbered
        except FileNotFoundError:
            return "ERROR: sandbox not prepared."
        except Exception as e:
            logger.exception("read failed")
            return f"ERROR: {type(e).__name__}: {e}"

    @tool
    def excel_sandbox_edit(old_string: str, new_string: str) -> str:
        """Exact find-and-replace inside the sandbox `.py`.

        `old_string` must appear EXACTLY ONCE in the file — otherwise the
        tool fails. Include enough surrounding context (3+ lines of prefix /
        suffix if needed) to make it unique.

        Args:
            old_string: Substring to find (verbatim, including whitespace).
            new_string: Replacement substring.
        """
        # Hard block: after too many executes without review, require review first.
        if svc.executes_since_review(bp_id) >= svc.HARD_BLOCK_EXECUTES_BEFORE_REVIEW:
            return (
                f"HARD BLOCK: {svc.executes_since_review(bp_id)} executes have "
                f"passed since the last excel_sandbox_review(). The edit tool "
                f"is REFUSING further edits until you call excel_sandbox_review(). "
                f"Call review, read the feedback, THEN continue editing."
            )
        # Guardrail: force an execute every N edits so the agent can't spiral.
        pending = svc.edits_since_execute(bp_id)
        if pending >= svc.MAX_EDITS_BEFORE_EXECUTE:
            return (
                f"CHECKPOINT REQUIRED: {pending} edits have accumulated since "
                f"the last excel_sandbox_execute(). Run excel_sandbox_execute() "
                f"NOW to verify your edits still produce a valid workbook. "
                f"After it succeeds, continue editing. If it fails, fix the "
                f"traceback before more edits."
            )
        try:
            r = svc.edit(bp_id, old_string, new_string)
            if not r.get("success"):
                return f"ERROR: {r.get('error', 'edit failed')}"
            svc.note_edit(bp_id)
            return (
                f"OK: edit applied at line {r.get('applied_at_line')}  "
                f"({svc.edits_since_execute(bp_id)}/{svc.MAX_EDITS_BEFORE_EXECUTE} "
                f"edits before next required excel_sandbox_execute)"
            )
        except FileNotFoundError:
            return "ERROR: sandbox not prepared."
        except Exception as e:
            logger.exception("edit failed")
            return f"ERROR: {type(e).__name__}: {e}"

    @tool
    def excel_sandbox_replace_method(method_name: str, new_body: str) -> str:
        """Replace the BODY of an existing method. Preserves the `def` signature.

        Use for larger rewrites of a single sheet-builder method where many
        lines change. For 1-3 line tweaks, prefer `excel_sandbox_edit`.

        Args:
            method_name: Short name (`_create_revenue_model_sheet`) or full
                `ClassName.method`.
            new_body: The NEW body as a code block (no `def` line). Indent
                style doesn't matter — it will be re-indented to match.
        """
        if svc.executes_since_review(bp_id) >= svc.HARD_BLOCK_EXECUTES_BEFORE_REVIEW:
            return (
                f"HARD BLOCK: {svc.executes_since_review(bp_id)} executes without review. "
                f"Call excel_sandbox_review() before replacing more methods."
            )
        pending = svc.edits_since_execute(bp_id)
        if pending >= svc.MAX_EDITS_BEFORE_EXECUTE:
            return (
                f"CHECKPOINT REQUIRED: {pending} edits pending. "
                f"Run excel_sandbox_execute() before replacing a method."
            )
        try:
            r = svc.replace_method(bp_id, method_name, new_body)
            if not r.get("success"):
                return f"ERROR: {r.get('error', 'replace_method failed')}"
            # replace_method counts as multiple edits — bump more aggressively
            svc.note_edit(bp_id)
            svc.note_edit(bp_id)
            svc.note_edit(bp_id)
            return (
                f"OK: method '{r.get('method')}' body replaced "
                f"({r.get('old_line_count')} → {r.get('new_line_count')} lines). "
                f"Run excel_sandbox_execute() before more edits."
            )
        except FileNotFoundError:
            return "ERROR: sandbox not prepared."
        except Exception as e:
            logger.exception("replace_method failed")
            return f"ERROR: {type(e).__name__}: {e}"

    @tool
    async def excel_sandbox_execute(
        company_name: str = "Company",
        currency: str = "USD",
        start_year: Optional[int] = None,
        projection_years: int = 5,
    ) -> str:
        """Import the sandbox module and run `generate_business_plan_template(...)`.

        Returns a JSON summary with `success`, `xlsx_path`, `sheets`, and
        any `traceback`. Call this after each edit batch to confirm you
        haven't broken the file.
        """
        try:
            # Auto-trigger review when too many executes have piled up without one.
            # This is stronger than returning a "HARD BLOCK" string (the agent
            # was ignoring those). Here we actually call the reviewer and return
            # its result to the agent, so review feedback is guaranteed.
            if (
                svc.executes_since_review(bp_id) >= svc.HARD_BLOCK_EXECUTES_BEFORE_REVIEW
                and review_callback is not None
            ):
                try:
                    auto_review = await review_callback()
                    svc.note_review(bp_id)
                    prefix = (
                        f"🔔 AUTO-REVIEW (you ran {svc.executes_since_review(bp_id)}+ "
                        f"execute(s) without calling review; the tool ran it for you). "
                        f"Read the review carefully and address each issue, then "
                        f"call excel_sandbox_review() again after your fixes.\n\n"
                    )
                    return prefix + json.dumps(auto_review, indent=2)
                except Exception as e:
                    logger.exception("auto-review failed")
                    return (
                        f"HARD BLOCK: {svc.executes_since_review(bp_id)} executes "
                        f"without review AND the auto-review failed ({type(e).__name__}). "
                        "Call excel_sandbox_review() manually."
                    )
            # First cheap check: AST parses?
            parse = svc.ast_parse_ok(bp_id)
            if not parse.get("ok"):
                return json.dumps({
                    "success": False,
                    "stage": "ast_parse",
                    "error": parse.get("error"),
                    "line": parse.get("line"),
                    "hint": "Fix the syntax error before re-running.",
                }, indent=2)

            # Run the sandbox module OFF the event loop with a hard timeout.
            # The generated code is agent-written: a slow or looping model
            # must never freeze the whole backend (svc.execute imports and
            # runs it in-process). On timeout the worker thread keeps
            # running to completion in the background, but the loop and the
            # agent are unblocked and the agent gets a clear error to act on.
            try:
                res = await asyncio.wait_for(
                    asyncio.to_thread(
                        svc.execute,
                        bp_id,
                        company_name=company_name,
                        currency=currency,
                        start_year=start_year,
                        projection_years=projection_years,
                    ),
                    timeout=120.0,
                )
            except asyncio.TimeoutError:
                return json.dumps({
                    "success": False,
                    "stage": "execute",
                    "error": "execution timed out after 120s",
                    "hint": (
                        "The sandbox code ran too long — look for an "
                        "accidental loop or an excessive projection range, "
                        "fix it, then execute again."
                    ),
                }, indent=2)
            svc.note_execute(bp_id)
            payload = res.as_dict()
            executes_pending = svc.executes_since_review(bp_id)
            banner = ""
            if res.success and executes_pending >= svc.MAX_EXECUTES_BEFORE_REVIEW:
                banner = (
                    f"⚠️  REVIEW REQUIRED NOW. You have run {executes_pending} "
                    f"execute(s) since the last excel_sandbox_review(). "
                    f"Your NEXT call MUST be excel_sandbox_review() — not another "
                    f"read, edit, or execute. Call review first, then respond to "
                    f"the feedback.\n\n"
                )
            return banner + json.dumps(payload, indent=2)
        except FileNotFoundError:
            return "ERROR: sandbox not prepared."
        except Exception as e:
            logger.exception("execute failed")
            return f"ERROR: {type(e).__name__}: {e}"

    @tool
    async def excel_sandbox_review() -> str:
        """Trigger the review loop (deterministic checks + LLM reviewer).

        Returns JSON `{approved, feedback, issues: [...]}`. If approved, the
        iteration skill will snapshot the sandbox to the Data Room. If not,
        address the feedback and call this tool again.
        """
        if review_callback is None:
            return json.dumps({
                "approved": False,
                "feedback": "Review is not configured for this run. "
                            "This tool is stubbed outside the normal export orchestration.",
                "issues": [],
            })
        try:
            result = await review_callback()
            svc.note_review(bp_id)
            return json.dumps(result, indent=2)
        except Exception as e:
            logger.exception("review_callback failed")
            return json.dumps({
                "approved": False,
                "feedback": f"Reviewer crashed: {type(e).__name__}: {e}",
                "issues": [],
            })

    return [
        excel_sandbox_list_methods,
        excel_sandbox_read,
        excel_sandbox_edit,
        excel_sandbox_replace_method,
        excel_sandbox_execute,
        excel_sandbox_review,
    ]
