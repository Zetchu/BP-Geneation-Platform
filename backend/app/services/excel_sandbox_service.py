"""
Excel sandbox service.

Owns the per-BP sandbox directory, its lifecycle (copy → edit → execute →
snapshot), and the low-level file operations the agent uses during the
sandbox-iterated Excel generation flow.

Layout (one per BP):

    {settings.bp_sandbox_root}/
        {bp_id}/
            excel_model.py        ← the mutable copy the agent edits
            output/
                bp_model.xlsx     ← result of the most recent execute()
            last_exec.log         ← stdout/traceback from last execute()

On first `prepare()`, we copy the canonical template from
`settings.bp_excel_template_path`. On subsequent `prepare()` calls, if the
caller passes a `seed_from_py_path`, we copy that file instead — used so
the next iteration starts from the most recently approved snapshot.
"""

from __future__ import annotations

import ast
import importlib.util
import logging
import os
import shutil
import sys
import tempfile
import textwrap
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class MethodLocation:
    name: str
    start_line: int  # line of `def` (1-indexed)
    end_line: int    # last line of the method body
    line_count: int

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "line_count": self.line_count,
        }


@dataclass
class ExecResult:
    success: bool
    xlsx_path: Optional[str]
    sheets: List[str]
    stdout: str
    traceback: Optional[str]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "xlsx_path": self.xlsx_path,
            "sheets": self.sheets,
            "stdout": self.stdout,
            "traceback": self.traceback,
        }


class ExcelSandboxService:
    """Per-BP sandbox lifecycle.

    Stateless at the service level — all state lives on disk under
    `{bp_sandbox_root}/{bp_id}/`.  Safe to instantiate once globally.

    In-memory counters per bp_id enforce a disciplined edit→execute→review
    cadence: the agent cannot queue unlimited blind edits without running
    `execute` / `review` between them. Counters reset on `prepare()`.
    """

    SANDBOX_FILENAME = "excel_model.py"
    OUTPUT_FILENAME = "bp_model.xlsx"

    # Hard guardrails that force the agent to checkpoint.
    # These defaults are tuned for the 2668-line template: one sheet-builder
    # commonly takes 3-8 edits, so 10 is ~one sheet's worth of work.
    MAX_EDITS_BEFORE_EXECUTE = 10
    MAX_EXECUTES_BEFORE_REVIEW = 3
    # After this many executes without a review, the edit/execute tools
    # HARD BLOCK and return an error-level checkpoint. Stops the "edit forever"
    # failure mode where the agent ignores soft nudges.
    HARD_BLOCK_EXECUTES_BEFORE_REVIEW = 5

    # Counter state: {bp_id: {edits_since_exec, execs_since_review}}
    _counters: Dict[str, Dict[str, int]] = {}

    # ---- paths ---------------------------------------------------------

    def _root(self) -> Path:
        root = Path(settings.bp_sandbox_root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def sandbox_dir(self, bp_id: str) -> Path:
        d = self._root() / bp_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "output").mkdir(exist_ok=True)
        return d

    def sandbox_py_path(self, bp_id: str) -> Path:
        return self.sandbox_dir(bp_id) / self.SANDBOX_FILENAME

    def sandbox_xlsx_path(self, bp_id: str) -> Path:
        return self.sandbox_dir(bp_id) / "output" / self.OUTPUT_FILENAME

    def _canonical_template_path(self) -> Path:
        """Resolve the configured canonical template path to a Path.

        Supports either an absolute path OR a path relative to the `backend/`
        root (the dir containing `app/`).
        """
        raw = settings.bp_excel_template_path
        p = Path(raw)
        if p.is_absolute() and p.exists():
            return p
        # Try relative to backend/ root (the cwd when uvicorn runs, or the
        # parent of the `app` package).
        backend_root = Path(__file__).resolve().parent.parent.parent  # .../backend
        candidate = backend_root / raw
        if candidate.exists():
            return candidate
        raise FileNotFoundError(
            f"Canonical Excel template not found at '{raw}' "
            f"(tried absolute + relative to {backend_root})"
        )

    # ---- lifecycle -----------------------------------------------------

    def prepare(self, bp_id: str, seed_from_py_path: Optional[str] = None) -> Path:
        """Create / reset the sandbox for this BP.

        If `seed_from_py_path` is given, copy that file in as the starting
        point. Otherwise copy the canonical template.
        """
        dst = self.sandbox_py_path(bp_id)
        src = Path(seed_from_py_path) if seed_from_py_path else self._canonical_template_path()
        if not src.exists():
            raise FileNotFoundError(f"Sandbox seed file not found: {src}")
        shutil.copy2(src, dst)
        # Reset checkpoint counters on prepare
        self._counters[bp_id] = {
            "edits_since_exec": 0,
            "execs_since_review": 0,
            "edits_since_review": 0,
        }
        logger.info(f"[sandbox:{bp_id}] prepared from {src} → {dst}")
        return dst

    # ---- cadence counters -------------------------------------------

    def _counter(self, bp_id: str) -> Dict[str, int]:
        if bp_id not in self._counters:
            self._counters[bp_id] = {"edits_since_exec": 0, "execs_since_review": 0}
        return self._counters[bp_id]

    def note_edit(self, bp_id: str) -> int:
        c = self._counter(bp_id)
        c["edits_since_exec"] += 1
        c["edits_since_review"] = c.get("edits_since_review", 0) + 1
        return c["edits_since_exec"]

    def note_execute(self, bp_id: str) -> None:
        c = self._counter(bp_id)
        c["edits_since_exec"] = 0
        c["execs_since_review"] += 1

    def note_review(self, bp_id: str) -> None:
        c = self._counter(bp_id)
        c["execs_since_review"] = 0
        c["edits_since_review"] = 0

    def edits_since_review(self, bp_id: str) -> int:
        return self._counter(bp_id).get("edits_since_review", 0)

    def edits_since_execute(self, bp_id: str) -> int:
        return self._counter(bp_id)["edits_since_exec"]

    def executes_since_review(self, bp_id: str) -> int:
        return self._counter(bp_id)["execs_since_review"]

    def reset(self, bp_id: str) -> None:
        """Wipe the sandbox directory completely."""
        d = self._root() / bp_id
        if d.exists():
            shutil.rmtree(d)
            logger.info(f"[sandbox:{bp_id}] reset")

    def exists(self, bp_id: str) -> bool:
        return self.sandbox_py_path(bp_id).exists()

    # ---- read / introspect --------------------------------------------

    def read_full(self, bp_id: str) -> str:
        return self.sandbox_py_path(bp_id).read_text(encoding="utf-8")

    def list_methods(self, bp_id: str) -> List[MethodLocation]:
        """Return every top-level def + class-method with its line range.

        Uses `ast.end_lineno` (Python ≥3.8) for accurate end-line detection.
        """
        source = self.read_full(bp_id)
        tree = ast.parse(source)
        out: List[MethodLocation] = []

        def record(node: ast.AST, prefix: str = "") -> None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = node.lineno
                end = getattr(node, "end_lineno", start) or start
                qualified = f"{prefix}{node.name}"
                out.append(
                    MethodLocation(
                        name=qualified,
                        start_line=start,
                        end_line=end,
                        line_count=end - start + 1,
                    )
                )

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    record(sub, prefix=f"{node.name}.")
            else:
                record(node)

        return out

    def find_method(self, bp_id: str, name: str) -> Optional[MethodLocation]:
        """Find a method by short name (no class prefix) or full `Class.method`."""
        methods = self.list_methods(bp_id)
        # Try exact match (qualified) first
        for m in methods:
            if m.name == name:
                return m
        # Fall back to suffix match on the last segment
        for m in methods:
            if m.name.split(".")[-1] == name:
                return m
        return None

    def read_method(self, bp_id: str, method_name: str) -> Optional[str]:
        loc = self.find_method(bp_id, method_name)
        if loc is None:
            return None
        return self.read_range(bp_id, loc.start_line, loc.end_line)

    def read_range(self, bp_id: str, start: int, end: int) -> str:
        source = self.read_full(bp_id)
        lines = source.splitlines()
        start = max(1, start)
        end = min(len(lines), end)
        selected = lines[start - 1 : end]
        # Prefix with line numbers for the agent's convenience
        numbered = "\n".join(f"{i + start:5d}  {line}" for i, line in enumerate(selected))
        return numbered

    # ---- edit ---------------------------------------------------------

    def edit(self, bp_id: str, old_string: str, new_string: str) -> Dict[str, Any]:
        """Exact find-and-replace. `old_string` must appear exactly ONCE."""
        path = self.sandbox_py_path(bp_id)
        source = path.read_text(encoding="utf-8")
        count = source.count(old_string)
        if count == 0:
            return {"success": False, "error": "old_string not found in sandbox"}
        if count > 1:
            return {
                "success": False,
                "error": f"old_string is ambiguous — appears {count} times; "
                         "include more surrounding context to make it unique",
            }
        new_source = source.replace(old_string, new_string, 1)
        path.write_text(new_source, encoding="utf-8")
        # Compute the 1-indexed line where the edit landed
        line = source[: source.index(old_string)].count("\n") + 1
        return {"success": True, "applied_at_line": line}

    def replace_method(self, bp_id: str, method_name: str, new_body: str) -> Dict[str, Any]:
        """Swap a method's body. Preserves the `def` signature line.

        `new_body` should be the indented body only (no `def` line, no final
        newline required). It is re-indented to 8 spaces (assumes the method
        is a class method — adjust if needed for top-level functions).
        """
        loc = self.find_method(bp_id, method_name)
        if loc is None:
            return {"success": False, "error": f"method '{method_name}' not found"}

        path = self.sandbox_py_path(bp_id)
        lines = path.read_text(encoding="utf-8").splitlines()

        def_line = lines[loc.start_line - 1]
        # Detect the indent of the body (first non-blank line after def)
        body_indent = "    "
        for ln in lines[loc.start_line : loc.end_line]:
            stripped = ln.lstrip()
            if stripped:
                body_indent = ln[: len(ln) - len(stripped)]
                break

        # Normalize incoming body: dedent it to zero, then re-indent
        dedented = textwrap.dedent(new_body).rstrip("\n")
        rebuilt_body = "\n".join(
            body_indent + ln if ln.strip() else ln for ln in dedented.splitlines()
        )

        before = lines[: loc.start_line - 1]
        after = lines[loc.end_line :]
        new_lines = before + [def_line] + rebuilt_body.splitlines() + after
        path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return {
            "success": True,
            "method": method_name,
            "old_line_count": loc.line_count,
            "new_line_count": rebuilt_body.count("\n") + 2,  # +def line, +off-by-one
        }

    # ---- execute ------------------------------------------------------

    def execute(
        self,
        bp_id: str,
        company_name: str = "Company",
        currency: str = "USD",
        start_year: Optional[int] = None,
        projection_years: int = 5,
    ) -> ExecResult:
        """Import the sandbox module and call its entry point.

        Uses importlib so tracebacks show real file/line numbers. Each call
        gets a fresh module object (no caching across executes).
        """
        py_path = self.sandbox_py_path(bp_id)
        xlsx_path = self.sandbox_xlsx_path(bp_id)

        # Clean previous output
        if xlsx_path.exists():
            try:
                xlsx_path.unlink()
            except OSError:
                pass

        module_name = f"_bp_sandbox_{bp_id.replace('-', '_')}"
        # Pop any cached version so edits are picked up.
        sys.modules.pop(module_name, None)

        spec = importlib.util.spec_from_file_location(module_name, py_path)
        if spec is None or spec.loader is None:
            return ExecResult(False, None, [], "", "could not create module spec")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module

        stdout_buf: List[str] = []

        # Capture stdout during exec
        import io
        from contextlib import redirect_stdout
        captured = io.StringIO()

        try:
            with redirect_stdout(captured):
                spec.loader.exec_module(module)
                entry = getattr(module, "generate_business_plan_template", None)
                if entry is None:
                    return ExecResult(
                        False,
                        None,
                        [],
                        captured.getvalue(),
                        "sandbox has no `generate_business_plan_template` function",
                    )
                entry(
                    output_path=str(xlsx_path),
                    company_name=company_name,
                    currency=currency,
                    start_year=start_year,
                    projection_years=projection_years,
                )
            stdout_buf.append(captured.getvalue())
        except Exception:
            tb = traceback.format_exc()
            return ExecResult(False, None, [], captured.getvalue(), tb)
        finally:
            # Keep the module around for introspection but don't hold it in sys.modules
            sys.modules.pop(module_name, None)

        if not xlsx_path.exists():
            return ExecResult(
                False, None, [], "\n".join(stdout_buf),
                "execution completed but no .xlsx was written at the expected path",
            )

        # Inspect workbook structure
        try:
            from openpyxl import load_workbook
            wb = load_workbook(str(xlsx_path), read_only=True)
            sheets = list(wb.sheetnames)
            wb.close()
        except Exception as e:
            return ExecResult(
                False, str(xlsx_path), [], "\n".join(stdout_buf),
                f"produced file could not be opened: {e}",
            )

        # Persist exec log alongside the xlsx for debugging
        try:
            (self.sandbox_dir(bp_id) / "last_exec.log").write_text(
                "\n".join(stdout_buf), encoding="utf-8"
            )
        except OSError:
            pass

        return ExecResult(True, str(xlsx_path), sheets, "\n".join(stdout_buf), None)

    # ---- syntax check -------------------------------------------------

    def ast_parse_ok(self, bp_id: str) -> Dict[str, Any]:
        source = self.read_full(bp_id)
        try:
            ast.parse(source)
            return {"ok": True}
        except SyntaxError as e:
            return {
                "ok": False,
                "error": str(e),
                "line": e.lineno,
                "offset": e.offset,
            }


# Singleton
_service: Optional[ExcelSandboxService] = None


def get_excel_sandbox_service() -> ExcelSandboxService:
    global _service
    if _service is None:
        _service = ExcelSandboxService()
    return _service
