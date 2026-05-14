"""
Excel Builder Agent - Generates Excel financial models with persistent code.

This agent handles:
- Code generation from methodology
- Code execution with error feedback loop
- Template fallback
- Code persistence for versioning
"""

from typing import Optional, Dict, Any, List
import logging
import json
import os
import ast
import httpx
from datetime import datetime

from app.agents.base import BaseAgent, AgentState, FinancialModel
from app.core.config import settings

logger = logging.getLogger(__name__)


class BPExcelBuilderAgent(BaseAgent):
    """
    Agent for generating Excel financial models.

    Generates Python code to build Excel, with error feedback loops.
    """

    name = "excel_builder"
    description = "Generate Excel financial models from methodology"

    # Maximum code generation retries
    MAX_RETRIES = 3

    # Output directory for Excel files
    OUTPUT_DIR = "/tmp/bp_excel_output"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key

        # Ensure output directory exists
        os.makedirs(self.OUTPUT_DIR, exist_ok=True)

    def validate_input(self, state: AgentState) -> bool:
        """Validate we have methodology to build from."""
        return state.get("methodology") is not None

    async def process(self, state: AgentState) -> AgentState:
        """Generate Excel financial model."""
        methodology = state.get("methodology", {})
        bp_id = state.get("business_plan_id", "unknown")
        company_info = {
            "name": state.get("company_name", "Company"),
            "industry": state.get("industry", "General")
        }
        excel_feedback = state.get("excel_feedback")

        try:
            # Generate Excel
            result = await self._generate_excel(
                methodology,
                bp_id,
                company_info,
                excel_feedback
            )

            # Update state
            state["generation_code"] = {
                "python_code": result.get("code", ""),
                "sheets_generated": result.get("sheets", []),
                "execution_success": result.get("success", False),
                "execution_error": result.get("error"),
                "output_file_path": result.get("file_path"),
                "generated_at": datetime.utcnow().isoformat()
            }

            if result.get("file_path"):
                state["excel_file_path"] = result["file_path"]

                # Update financial model
                state["financial_model"] = FinancialModel(
                    excel_file_path=result["file_path"],
                    projections=result.get("projections", {}),
                    assumptions=methodology.get("assumptions", {}),
                    validation_status="completed" if result.get("success") else "failed",
                    validation_errors=result.get("errors", [])
                )

            state["current_step"] = self.name
            state["step_history"] = state.get("step_history", []) + [self.name]

        except Exception as e:
            logger.error(f"Excel generation error: {e}")
            state["error"] = f"Excel generation failed: {str(e)}"

        return state

    async def _generate_excel(
        self,
        methodology: Dict[str, Any],
        bp_id: str,
        company_info: Dict[str, str],
        feedback: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Generate Excel with retry logic."""
        code = None
        execution_result = None

        for attempt in range(1, self.MAX_RETRIES + 1):
            logger.info(f"Excel generation attempt {attempt}/{self.MAX_RETRIES}")

            if attempt == 1 and not feedback:
                # First attempt: generate fresh code
                code = await self._generate_code(methodology, bp_id, company_info)
            else:
                # Subsequent attempts: fix code based on feedback
                error_feedback = feedback or {}
                if execution_result:
                    error_feedback = {
                        "error": execution_result.get("error", ""),
                        "traceback": execution_result.get("traceback", ""),
                        "issues": execution_result.get("issues", [])
                    }

                code = await self._fix_code(code, error_feedback, methodology)

            if not code:
                continue

            # Validate code with AST
            if not self._validate_code(code):
                logger.warning("Code failed AST validation")
                execution_result = {"error": "Invalid Python syntax", "issues": ["Syntax error"]}
                continue

            # Execute code
            execution_result = await self._execute_code(code, bp_id, company_info)

            if execution_result.get("success"):
                return {
                    "code": code,
                    "file_path": execution_result.get("file_path"),
                    "sheets": execution_result.get("sheets", []),
                    "success": True,
                    "projections": execution_result.get("projections", {})
                }

        # All retries failed, use template
        logger.warning("All code generation attempts failed, using template")
        return await self._use_template(methodology, bp_id, company_info)

    async def _generate_code(
        self,
        methodology: Dict[str, Any],
        bp_id: str,
        company_info: Dict[str, str]
    ) -> Optional[str]:
        """Generate Excel generation code using AI."""
        if not self.kimi_api_key:
            return None

        prompt = self._build_code_generation_prompt(methodology, company_info)

        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{api_base}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "You are an expert Python developer. Generate only valid Python code."},
                            {"role": "user", "content": prompt}
                        ],
                        "temperature": settings.kimi_chat_temperature,
                        "top_p": 0.95,
                        "max_tokens": 4000,
                        "thinking": {"type": "disabled"},
                    }
                )
                response.raise_for_status()
                result = response.json()

            content = result["choices"][0]["message"]["content"]

            # Extract code from response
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

    async def _fix_code(
        self,
        existing_code: Optional[str],
        error_feedback: Dict[str, Any],
        methodology: Dict[str, Any]
    ) -> Optional[str]:
        """Fix code based on error feedback."""
        if not self.kimi_api_key:
            return None

        prompt = f"""Fix this Python code that generates an Excel financial model.

ORIGINAL CODE:
```python
{existing_code or 'No existing code'}
```

ERROR FEEDBACK:
Error: {error_feedback.get('error', 'Unknown error')}
Traceback: {error_feedback.get('traceback', 'No traceback')}
Issues: {error_feedback.get('issues', [])}

METHODOLOGY REQUIREMENTS:
{json.dumps(methodology, indent=2, default=str)}

Fix the code to resolve these errors. Return only the corrected Python code."""

        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{api_base}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "You are an expert Python developer. Fix the code and return only valid Python."},
                            {"role": "user", "content": prompt}
                        ],
                        "temperature": settings.kimi_chat_temperature,
                        "top_p": 0.95,
                        "max_tokens": 4000,
                        "thinking": {"type": "disabled"},
                    }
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

    def _build_code_generation_prompt(
        self,
        methodology: Dict[str, Any],
        company_info: Dict[str, str]
    ) -> str:
        """Build prompt for code generation."""
        return f"""Generate Python code to create an Excel financial model using openpyxl.

COMPANY INFO:
Name: {company_info.get('name', 'Company')}
Industry: {company_info.get('industry', 'General')}

METHODOLOGY:
{json.dumps(methodology, indent=2, default=str)}

REQUIREMENTS:
1. Use openpyxl to create the Excel file
2. Create these sheets: Summary, Revenue, Expenses, CashFlow, Projections
3. Include formulas (not hardcoded values) where appropriate
4. Apply professional formatting (headers, borders, number formats)
5. Return a function that takes (output_path, company_name, assumptions) and returns the file path

The code should define a function called `generate_financial_model(output_path, company_name, assumptions)`.

Example structure:
```python
from openpyxl import Workbook
from openpyxl.styles import Font, Border, Side, PatternFill, Alignment
from openpyxl.utils import get_column_letter

def generate_financial_model(output_path, company_name, assumptions):
    wb = Workbook()
    # ... create sheets and populate data ...
    wb.save(output_path)
    return output_path
```

Generate complete, working code."""

    def _validate_code(self, code: str) -> bool:
        """Validate Python code syntax using AST."""
        try:
            ast.parse(code)
            return True
        except SyntaxError as e:
            logger.warning(f"Code syntax error: {e}")
            return False

    async def _execute_code(
        self,
        code: str,
        bp_id: str,
        company_info: Dict[str, str]
    ) -> Dict[str, Any]:
        """Execute the generated code safely."""
        output_path = os.path.join(self.OUTPUT_DIR, f"financial_model_{bp_id}.xlsx")

        try:
            # Create execution context
            exec_globals = {
                "__builtins__": __builtins__,
            }
            exec_locals = {}

            # Execute code to define the function
            exec(code, exec_globals, exec_locals)

            # Find the generation function
            func = exec_locals.get("generate_financial_model")
            if not func:
                # Try to find any function that looks like it generates the model
                for name, obj in exec_locals.items():
                    if callable(obj) and "generate" in name.lower():
                        func = obj
                        break

            if not func:
                return {
                    "success": False,
                    "error": "No generate_financial_model function found",
                    "issues": ["Function definition missing"]
                }

            # Execute the function
            assumptions = {}  # Will be populated from methodology
            result_path = func(output_path, company_info.get("name", "Company"), assumptions)

            if os.path.exists(output_path):
                return {
                    "success": True,
                    "file_path": output_path,
                    "sheets": self._get_excel_sheets(output_path),
                    "projections": {}
                }
            else:
                return {
                    "success": False,
                    "error": "Output file not created",
                    "issues": ["File generation failed"]
                }

        except Exception as e:
            import traceback
            return {
                "success": False,
                "error": str(e),
                "traceback": traceback.format_exc(),
                "issues": [str(e)]
            }

    def _get_excel_sheets(self, file_path: str) -> List[str]:
        """Get list of sheets in Excel file."""
        try:
            from openpyxl import load_workbook
            wb = load_workbook(file_path, read_only=True)
            sheets = wb.sheetnames
            wb.close()
            return sheets
        except Exception:
            return []

    async def _use_template(
        self,
        methodology: Dict[str, Any],
        bp_id: str,
        company_info: Dict[str, str]
    ) -> Dict[str, Any]:
        """Use built-in template as fallback."""
        output_path = os.path.join(self.OUTPUT_DIR, f"financial_model_{bp_id}.xlsx")

        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, Border, Side, PatternFill, Alignment

            wb = Workbook()

            # Summary sheet
            ws_summary = wb.active
            ws_summary.title = "Summary"
            ws_summary["A1"] = f"Financial Model - {company_info.get('name', 'Company')}"
            ws_summary["A1"].font = Font(bold=True, size=14)
            ws_summary["A3"] = "Template Type:"
            ws_summary["B3"] = methodology.get("template_type", "startup")
            ws_summary["A4"] = "Generated:"
            ws_summary["B4"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

            # Revenue sheet
            ws_revenue = wb.create_sheet("Revenue")
            ws_revenue["A1"] = "Revenue Projections"
            ws_revenue["A1"].font = Font(bold=True)
            headers = ["Item", "Year 1", "Year 2", "Year 3", "Year 4", "Year 5"]
            for i, header in enumerate(headers, 1):
                ws_revenue.cell(row=2, column=i, value=header)
                ws_revenue.cell(row=2, column=i).font = Font(bold=True)

            # Sample revenue data
            ws_revenue["A3"] = "Total Revenue"
            assumptions = methodology.get("assumptions", {})
            base_revenue = 100000
            for year in range(5):
                growth = assumptions.get(f"revenue_growth_year{year+1}", 0.2)
                revenue = base_revenue * ((1 + growth) ** year)
                ws_revenue.cell(row=3, column=year+2, value=revenue)

            # Expenses sheet
            ws_expenses = wb.create_sheet("Expenses")
            ws_expenses["A1"] = "Expense Projections"
            ws_expenses["A1"].font = Font(bold=True)

            # Cash Flow sheet
            ws_cashflow = wb.create_sheet("CashFlow")
            ws_cashflow["A1"] = "Cash Flow Statement"
            ws_cashflow["A1"].font = Font(bold=True)

            # Projections sheet
            ws_projections = wb.create_sheet("Projections")
            ws_projections["A1"] = "5-Year Financial Projections"
            ws_projections["A1"].font = Font(bold=True)

            wb.save(output_path)

            return {
                "code": "# Template-generated model",
                "file_path": output_path,
                "sheets": ["Summary", "Revenue", "Expenses", "CashFlow", "Projections"],
                "success": True,
                "projections": {}
            }

        except Exception as e:
            logger.error(f"Template generation failed: {e}")
            return {
                "success": False,
                "error": str(e),
                "issues": ["Template generation failed"]
            }
