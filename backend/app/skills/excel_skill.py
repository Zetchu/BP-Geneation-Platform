"""
Excel Skill - Financial model Excel generation.

Extracted from excel_builder.py. Generates Excel files from methodology
using AI code generation with retry loops and template fallback.
"""

from typing import Any, Dict, List, Optional
import logging
import json
import os
import ast
import httpx
from datetime import datetime

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.skills.kimi_builtin_skill import get_builtin_tools

logger = logging.getLogger(__name__)

OUTPUT_DIR = "/tmp/bp_excel_output"


class ExcelSkill(BaseSkill):
    """Skill for generating Excel financial models."""

    name = "excel"
    description = "Generate and validate Excel financial models from methodology"

    MAX_RETRIES = 3

    def __init__(self, config=None):
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        super().__init__(config)

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="generate_excel_model",
            description="Generate an Excel financial model from methodology and business context",
            parameters=[
                ToolParameter(name="methodology", type="object", description="Financial methodology"),
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
                ToolParameter(name="company_name", type="string", description="Company name", required=False),
                ToolParameter(name="industry", type="string", description="Industry", required=False),
                ToolParameter(name="feedback", type="object", description="Revision feedback", required=False),
            ],
            handler=self._generate_excel_model,
        ))

        self._add_tool(Tool(
            name="validate_excel",
            description="Validate that an Excel file exists and has expected sheets",
            parameters=[
                ToolParameter(name="file_path", type="string", description="Path to the Excel file"),
                ToolParameter(name="expected_sheets", type="array",
                              description="List of expected sheet names", required=False,
                              items_type="string"),
            ],
            handler=self._validate_excel,
        ))

    def _get_api_config(self):
        if settings.kimi_api_key:
            return settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model
        return None, None, None

    async def _generate_excel_model(
        self,
        methodology: Dict[str, Any],
        bp_id: str,
        company_name: str = "Company",
        industry: str = "General",
        feedback: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        """Generate an Excel financial model with retry loop."""
        company_info = {"name": company_name, "industry": industry}
        code = None
        execution_result = None

        for attempt in range(1, self.MAX_RETRIES + 1):
            logger.info(f"Excel generation attempt {attempt}/{self.MAX_RETRIES}")

            if attempt == 1 and not feedback:
                code = await self._generate_code(methodology, company_info)
            else:
                error_fb = feedback or {}
                if execution_result:
                    error_fb = {
                        "error": execution_result.get("error", ""),
                        "traceback": execution_result.get("traceback", ""),
                        "issues": execution_result.get("issues", []),
                    }
                code = await self._fix_code(code, error_fb, methodology)

            if not code:
                continue

            if not self._validate_code_syntax(code):
                execution_result = {"error": "Invalid Python syntax", "issues": ["Syntax error"]}
                continue

            execution_result = await self._execute_code(code, bp_id, company_info)

            if execution_result.get("success"):
                return SkillResult.ok(
                    data={
                        "code": code,
                        "file_path": execution_result["file_path"],
                        "sheets": execution_result.get("sheets", []),
                        "projections": execution_result.get("projections", {}),
                    },
                    message=f"Excel model generated at {execution_result['file_path']}",
                )

        # All retries failed — use template
        logger.warning("All code generation attempts failed, using template")
        template_result = await self._use_template(methodology, bp_id, company_info)
        if template_result.get("success"):
            return SkillResult.partial(
                data=template_result,
                message="Excel generated using template fallback",
                errors=["AI code generation failed, template used"],
            )
        return SkillResult.fail("Excel generation failed after all attempts")

    async def _validate_excel(
        self,
        file_path: str,
        expected_sheets: Optional[List[str]] = None,
    ) -> SkillResult:
        if not os.path.exists(file_path):
            return SkillResult.fail(f"File not found: {file_path}")

        sheets = self._get_excel_sheets(file_path)
        missing = []
        if expected_sheets:
            missing = [s for s in expected_sheets if s not in sheets]

        data = {"file_path": file_path, "sheets": sheets, "missing_sheets": missing}
        if missing:
            return SkillResult.partial(data=data, message=f"Missing sheets: {', '.join(missing)}")
        return SkillResult.ok(data=data, message="Excel file validated")

    # ---- Code generation ----

    async def _generate_code(self, methodology: Dict[str, Any], company_info: Dict[str, str]) -> Optional[str]:
        api_base, api_key, model = self._get_api_config()
        if not api_base:
            return None

        prompt = f"""Generate Python code to create an Excel financial model using openpyxl.

COMPANY INFO:
Name: {company_info.get('name', 'Company')}
Industry: {company_info.get('industry', 'General')}

METHODOLOGY:
{json.dumps(methodology, indent=2, default=str)}

REQUIREMENTS:
1. Use openpyxl to create the Excel file
2. Create these sheets: Summary, Revenue, Expenses, CashFlow, Projections
3. Include formulas (not hardcoded values) where appropriate
4. Apply professional formatting
5. Return a function: generate_financial_model(output_path, company_name, assumptions) -> str

Generate complete, working code."""

        try:
            payload: Dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are an expert Python developer. Generate only valid Python code."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": settings.kimi_chat_temperature,
                "top_p": 0.95,
                "thinking": {"type": "disabled"},
                "max_tokens": 4000,
            }

            # Include $code_runner + $rethink for code generation assistance
            builtin_tools = get_builtin_tools("code_generation")
            if builtin_tools:
                payload["tools"] = builtin_tools

            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{api_base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
                result = response.json()

            content = result["choices"][0]["message"]["content"]
            if "```python" in content:
                code = content.split("```python")[1].split("```")[0]
            elif "```" in content:
                code = content.split("```")[1].split("```")[0]
            else:
                code = content
            return code.strip()
        except Exception as e:
            logger.error(f"Code generation API error: {e}")
            return None

    async def _fix_code(self, code: Optional[str], feedback: Dict[str, Any], methodology: Dict[str, Any]) -> Optional[str]:
        api_base, api_key, model = self._get_api_config()
        if not api_base:
            return None

        prompt = f"""Fix this Python code that generates an Excel financial model.

ORIGINAL CODE:
```python
{code or 'No existing code'}
```

ERROR FEEDBACK:
Error: {feedback.get('error', 'Unknown error')}
Traceback: {feedback.get('traceback', 'No traceback')}
Issues: {feedback.get('issues', [])}

Fix the code to resolve these errors. Return only the corrected Python code."""

        try:
            payload: Dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are an expert Python developer. Fix the code and return only valid Python."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": settings.kimi_chat_temperature,
                "top_p": 0.95,
                "thinking": {"type": "disabled"},
                "max_tokens": 4000,
            }

            # Include $code_runner for testing the fix
            builtin_tools = get_builtin_tools("code_generation")
            if builtin_tools:
                payload["tools"] = builtin_tools

            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{api_base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
                result = response.json()

            content = result["choices"][0]["message"]["content"]
            if "```python" in content:
                code = content.split("```python")[1].split("```")[0]
            elif "```" in content:
                code = content.split("```")[1].split("```")[0]
            else:
                code = content
            return code.strip()
        except Exception as e:
            logger.error(f"Code fix API error: {e}")
            return None

    def _validate_code_syntax(self, code: str) -> bool:
        try:
            ast.parse(code)
            return True
        except SyntaxError:
            return False

    _FORBIDDEN_PATTERNS = [
        "import os", "import sys", "import subprocess", "import shutil",
        "import socket", "import http", "import urllib",
        "__import__", "eval(", "exec(", "compile(",
        "os.system", "os.popen", "subprocess.",
    ]

    def _validate_code_safety(self, code: str) -> Optional[str]:
        """Check generated code for dangerous patterns. Returns error message or None."""
        for pattern in self._FORBIDDEN_PATTERNS:
            if pattern in code:
                return f"Forbidden pattern in generated code: '{pattern}'"
        return None

    async def _execute_code(self, code: str, bp_id: str, company_info: Dict[str, str]) -> Dict[str, Any]:
        output_path = os.path.join(OUTPUT_DIR, f"financial_model_{bp_id}.xlsx")

        # Security check: validate code doesn't contain dangerous patterns
        safety_error = self._validate_code_safety(code)
        if safety_error:
            return {"success": False, "error": safety_error}

        try:
            exec_globals = {"__builtins__": __builtins__}
            exec_locals: Dict[str, Any] = {}
            exec(code, exec_globals, exec_locals)  # noqa: S102

            func = exec_locals.get("generate_financial_model")
            if not func:
                for name, obj in exec_locals.items():
                    if callable(obj) and "generate" in name.lower():
                        func = obj
                        break

            if not func:
                return {"success": False, "error": "No generate_financial_model function found"}

            func(output_path, company_info.get("name", "Company"), {})

            if os.path.exists(output_path):
                return {
                    "success": True,
                    "file_path": output_path,
                    "sheets": self._get_excel_sheets(output_path),
                }
            return {"success": False, "error": "Output file not created"}
        except Exception as e:
            import traceback
            return {"success": False, "error": str(e), "traceback": traceback.format_exc(), "issues": [str(e)]}

    def _get_excel_sheets(self, file_path: str) -> List[str]:
        try:
            from openpyxl import load_workbook
            wb = load_workbook(file_path, read_only=True)
            sheets = wb.sheetnames
            wb.close()
            return sheets
        except Exception:
            return []

    async def _use_template(self, methodology: Dict[str, Any], bp_id: str, company_info: Dict[str, str]) -> Dict[str, Any]:
        output_path = os.path.join(OUTPUT_DIR, f"financial_model_{bp_id}.xlsx")
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font

            wb = Workbook()
            ws = wb.active
            ws.title = "Summary"
            ws["A1"] = f"Financial Model — {company_info.get('name', 'Company')}"
            ws["A1"].font = Font(bold=True, size=14)
            ws["A3"] = "Template Type:"
            ws["B3"] = methodology.get("template_type", "startup")
            ws["A4"] = "Generated:"
            ws["B4"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

            for sheet_name in ("Revenue", "Expenses", "CashFlow", "Projections"):
                ws_new = wb.create_sheet(sheet_name)
                ws_new["A1"] = sheet_name
                ws_new["A1"].font = Font(bold=True)

            wb.save(output_path)
            return {
                "code": "# Template-generated model",
                "file_path": output_path,
                "sheets": ["Summary", "Revenue", "Expenses", "CashFlow", "Projections"],
                "success": True,
            }
        except Exception as e:
            logger.error(f"Template generation failed: {e}")
            return {"success": False, "error": str(e)}
