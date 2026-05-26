"""
Review Skill - Quality validation for methodology and Excel outputs.

Extracted from reviewer.py. Provides AI and rule-based review capabilities
with structured feedback for iterative improvement.
"""

from typing import Any, Dict, List, Optional
import logging
import json
import httpx

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.skills.kimi_builtin_skill import get_builtin_tools

logger = logging.getLogger(__name__)


class ReviewSkill(BaseSkill):
    """Skill for reviewing and validating methodology and financial outputs."""

    name = "review"
    description = "Review methodology, Excel outputs, and score quality with structured feedback"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="review_methodology",
            description="Review a financial methodology for correctness and completeness",
            parameters=[
                ToolParameter(name="methodology", type="object", description="The methodology to review"),
                ToolParameter(name="extracted_data", type="object",
                              description="Extracted data context", required=False),
                ToolParameter(name="research_data", type="object",
                              description="Research data context", required=False),
            ],
            handler=self._review_methodology,
        ))

        self._add_tool(Tool(
            name="review_excel",
            description="Review Excel generation code and output for correctness",
            parameters=[
                ToolParameter(name="generation_code", type="object",
                              description="The generation code/result to review"),
                ToolParameter(name="methodology", type="object",
                              description="The methodology it should implement"),
            ],
            handler=self._review_excel,
        ))

        self._add_tool(Tool(
            name="score_quality",
            description="Score the overall quality of a business plan section",
            parameters=[
                ToolParameter(name="content", type="string", description="Content to score"),
                ToolParameter(name="section_type", type="string", description="Type of BP section"),
            ],
            handler=self._score_quality,
        ))

    def _get_api_config(self):
        if settings.kimi_api_key:
            return settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model
        return None, None, None

    async def _review_methodology(
        self,
        methodology: Dict[str, Any],
        extracted_data: Optional[Dict[str, Any]] = None,
        research_data: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        api_base, api_key, model = self._get_api_config()

        if api_base:
            try:
                result = await self._review_methodology_with_ai(
                    methodology, extracted_data, research_data,
                    api_base, api_key, model,
                )
                return SkillResult.ok(data=result, message="Methodology reviewed with AI")
            except Exception as e:
                logger.error(f"AI methodology review failed: {e}")

        result = self._review_methodology_fallback(methodology)
        return SkillResult.ok(data=result, message="Methodology reviewed with rule-based fallback")

    async def _review_excel(
        self,
        generation_code: Dict[str, Any],
        methodology: Dict[str, Any],
    ) -> SkillResult:
        api_base, api_key, model = self._get_api_config()

        if api_base:
            try:
                result = await self._review_excel_with_ai(
                    generation_code, methodology,
                    api_base, api_key, model,
                )
                return SkillResult.ok(data=result, message="Excel reviewed with AI")
            except Exception as e:
                logger.error(f"AI Excel review failed: {e}")

        result = self._review_excel_fallback(generation_code)
        return SkillResult.ok(data=result, message="Excel reviewed with rule-based fallback")

    async def _score_quality(self, content: str, section_type: str) -> SkillResult:
        """Score a BP section's quality."""
        score = 0.0
        feedback: List[str] = []

        # Basic length check
        word_count = len(content.split())
        if word_count < 50:
            feedback.append("Content is too short — aim for at least 200 words")
            score += 0.2
        elif word_count < 200:
            feedback.append("Content could be more detailed")
            score += 0.5
        else:
            score += 0.6

        # Check for structure (headers, lists)
        if "##" in content or "**" in content:
            score += 0.05
        else:
            feedback.append("Consider adding markdown headers or bold text for structure")

        if "- " in content or "1." in content:
            score += 0.05

        # Check for data-backed claims in data-heavy sections
        data_sections = ("market-analysis", "financials", "business-model", "funding-request")
        if section_type in data_sections:
            has_numbers = any(c.isdigit() for c in content)
            has_dollar_signs = "$" in content
            has_percentages = "%" in content
            if has_numbers and (has_dollar_signs or has_percentages):
                score += 0.15
            else:
                feedback.append("Data-driven sections should include specific numbers, dollar amounts, or percentages")
                score -= 0.1

        # Check for vague/placeholder language
        vague_phrases = [
            "several billion", "significant market", "growing rapidly",
            "various factors", "major competitor", "general estimate",
            "estimated at several", "varies by segment",
        ]
        found_vague = [p for p in vague_phrases if p.lower() in content.lower()]
        if found_vague:
            feedback.append(f"Contains vague language that should be replaced with specific data: {', '.join(found_vague)}")
            score -= 0.1 * len(found_vague)

        score = max(0.0, min(score, 1.0))

        return SkillResult.ok(
            data={"score": round(score, 2), "feedback": feedback, "word_count": word_count},
            message=f"Quality score: {score:.0%}",
        )

    # ---- AI review implementations ----

    async def _review_methodology_with_ai(
        self,
        methodology: Dict[str, Any],
        extracted_data: Optional[Dict[str, Any]],
        research_data: Optional[Dict[str, Any]],
        api_base: str,
        api_key: str,
        model: str,
    ) -> Dict[str, Any]:
        context = {"extracted_data": extracted_data, "research_data": research_data}

        prompt = f"""Review this financial methodology for a business plan.

METHODOLOGY:
{json.dumps(methodology, indent=2, default=str)}

CONTEXT:
{json.dumps(context, indent=2, default=str)}

REVIEW CRITERIA:
1. assumptions_realistic — Are financial assumptions realistic for this industry?
2. approach_fits_industry — Does the approach match the business type?
3. data_gaps_addressed — Are identified data gaps reasonable?
4. rationale_coherent — Is the rationale logical and well-explained?
5. template_appropriate — Is the selected template appropriate?

Return JSON:
{{
    "approved": true/false,
    "issues": [
        {{"description": "issue", "severity": "minor|major|critical", "field": "field_name", "suggestion": "fix"}}
    ],
    "suggestions": ["improvement suggestions"],
    "reviewer_notes": "overall assessment",
    "confidence_score": 0.0 to 1.0
}}

Only reject (approved=false) for MAJOR or CRITICAL issues."""

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a financial methodology reviewer. Respond only with valid JSON."},
                {"role": "user", "content": prompt},
            ],
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 2000,
        }

        # Include $rethink + $web_search for thorough analysis
        builtin_tools = get_builtin_tools("financial_analysis")
        if builtin_tools:
            payload["tools"] = builtin_tools

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]

        return json.loads(content)

    async def _review_excel_with_ai(
        self,
        generation_code: Dict[str, Any],
        methodology: Dict[str, Any],
        api_base: str,
        api_key: str,
        model: str,
    ) -> Dict[str, Any]:
        prompt = f"""Review this Excel generation code for a financial model.

GENERATION CODE:
{json.dumps(generation_code, indent=2, default=str)}

METHODOLOGY IT SHOULD IMPLEMENT:
{json.dumps(methodology, indent=2, default=str)}

REVIEW CRITERIA:
1. formulas_valid — Are Excel formulas syntactically correct?
2. numbers_realistic — Are projected numbers realistic?
3. sheets_complete — Are all required sheets generated?
4. cross_references_correct — Do cross-sheet references work?
5. methodology_aligned — Does the code implement the methodology?

Return JSON:
{{
    "approved": true/false,
    "issues": [{{"description": "issue", "severity": "minor|major|critical"}}],
    "suggestions": ["improvement suggestions"],
    "reviewer_notes": "overall assessment"
}}"""

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a financial model code reviewer. Respond only with valid JSON."},
                {"role": "user", "content": prompt},
            ],
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 2000,
        }

        # Include $code_runner + $rethink for code review
        builtin_tools = get_builtin_tools("code_generation")
        if builtin_tools:
            payload["tools"] = builtin_tools

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]

        return json.loads(content)

    # ---- Fallback implementations ----

    def _review_methodology_fallback(self, methodology: Dict[str, Any]) -> Dict[str, Any]:
        issues: List[Dict[str, Any]] = []
        assumptions = methodology.get("assumptions", {})

        # Check for unconfirmed default assumptions
        if methodology.get("_requires_user_confirmation"):
            issues.append({
                "description": "Methodology uses assumptions that have NOT been confirmed by user",
                "severity": "critical", "field": "assumptions",
                "suggestion": "Present all assumptions to user and get explicit confirmation before proceeding",
            })
        if methodology.get("_assumptions_provenance") == "default_template":
            issues.append({
                "description": "All assumptions are from default template — no user or research input",
                "severity": "major", "field": "_assumptions_provenance",
                "suggestion": "Use research tools or ask user for actual business metrics",
            })

        # Revenue growth checks (tighter bounds)
        if assumptions.get("revenue_growth_year1", 0) > 1.0:
            issues.append({
                "description": "Revenue growth > 100% in year 1 is aggressive — requires justification",
                "severity": "major", "field": "revenue_growth_year1",
                "suggestion": "Consider 20-80% for early-stage, 100%+ only with strong evidence",
            })
        # Margin checks (tighter bounds with lower-bound)
        if assumptions.get("gross_margin", 0) > 0.85:
            issues.append({
                "description": "Gross margin > 85% — verify this is realistic for the specific business",
                "severity": "major", "field": "gross_margin",
            })
        if 0 < assumptions.get("gross_margin", 0.5) < 0.05:
            issues.append({
                "description": "Gross margin < 5% is extremely low — may indicate an error",
                "severity": "major", "field": "gross_margin",
            })
        if not methodology.get("approach"):
            issues.append({"description": "Missing financial approach", "severity": "critical", "field": "approach"})
        if not methodology.get("key_metrics"):
            issues.append({"description": "No key metrics defined", "severity": "major", "field": "key_metrics"})

        critical = [i for i in issues if i["severity"] == "critical"]
        major = [i for i in issues if i["severity"] == "major"]
        approved = len(critical) == 0 and len(major) == 0  # Stricter: no major issues allowed

        return {
            "approved": approved,
            "issues": issues,
            "suggestions": ["Consider industry benchmarks", "Validate assumptions with market data"],
            "reviewer_notes": "Rule-based review completed",
            "confidence_score": 0.6,
        }

    def _review_excel_fallback(self, generation_code: Dict[str, Any]) -> Dict[str, Any]:
        issues: List[Dict[str, Any]] = []

        if not generation_code.get("execution_success", True):
            issues.append({
                "description": f"Code execution failed: {generation_code.get('execution_error', 'Unknown')}",
                "severity": "critical",
            })
        if not generation_code.get("file_path") and not generation_code.get("output_file_path"):
            issues.append({"description": "No output file generated", "severity": "critical"})

        sheets = generation_code.get("sheets", []) or generation_code.get("sheets_generated", [])
        for required in ("Summary", "Revenue", "Expenses"):
            if required not in sheets:
                issues.append({"description": f"Missing required sheet: {required}", "severity": "major"})

        critical = [i for i in issues if i["severity"] == "critical"]
        approved = len(critical) == 0

        return {
            "approved": approved,
            "issues": issues,
            "suggestions": ["Verify formula references", "Check number formatting"],
            "reviewer_notes": "Rule-based review completed",
        }
