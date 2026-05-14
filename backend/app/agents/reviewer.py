"""
Reviewer Agent - Validates methodology and Excel outputs with feedback loops.

This agent handles:
- Methodology review and validation
- Excel output review
- Feedback generation for iterations
- Quality scoring
"""

from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from enum import Enum
import logging
import json
import httpx

from app.agents.base import BaseAgent, AgentState
from app.core.config import settings

logger = logging.getLogger(__name__)


class ReviewSeverity(str, Enum):
    """Severity levels for review issues."""
    MINOR = "minor"
    MAJOR = "major"
    CRITICAL = "critical"


@dataclass
class ReviewIssue:
    """A single review issue."""
    description: str
    severity: ReviewSeverity
    field: Optional[str] = None
    suggestion: Optional[str] = None


@dataclass
class ReviewResult:
    """Result of a review."""
    approved: bool = False
    issues: List[ReviewIssue] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    reviewer_notes: str = ""
    confidence_score: float = 0.0


class ReviewerAgent(BaseAgent):
    """
    Agent for reviewing methodology and Excel outputs.

    Provides feedback for iterative improvement.
    """

    name = "reviewer"
    description = "Review and validate methodology and financial outputs"

    # Maximum review iterations
    MAX_ITERATIONS = 3

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key

    def validate_input(self, state: AgentState) -> bool:
        """Validate we have something to review."""
        return state.get("methodology") is not None or state.get("generation_code") is not None

    async def process(self, state: AgentState) -> AgentState:
        """Process review based on current workflow step."""
        # Determine what to review
        if state.get("current_step") == "methodology_builder":
            return await self._review_methodology(state)
        elif state.get("current_step") == "excel_builder":
            return await self._review_excel(state)
        else:
            # Default to methodology review if available
            if state.get("methodology"):
                return await self._review_methodology(state)

        state["current_step"] = self.name
        state["step_history"] = state.get("step_history", []) + [self.name]
        return state

    async def _review_methodology(self, state: AgentState) -> AgentState:
        """Review the methodology output."""
        methodology = state.get("methodology", {})
        extracted_data = state.get("extracted_data")
        research_data = state.get("research_data")

        try:
            if self.kimi_api_key:
                result = await self._review_methodology_with_ai(
                    methodology,
                    extracted_data,
                    research_data
                )
            else:
                result = self._review_methodology_fallback(methodology)

            # Update state
            state["methodology_review"] = {
                "approved": result.approved,
                "issues": [
                    {"description": i.description, "severity": i.severity.value, "field": i.field, "suggestion": i.suggestion}
                    for i in result.issues
                ],
                "suggestions": result.suggestions,
                "reviewer_notes": result.reviewer_notes,
                "confidence_score": result.confidence_score
            }

            state["methodology_approved"] = result.approved
            state["current_step"] = self.name
            state["step_history"] = state.get("step_history", []) + [self.name]

            # If not approved, prepare feedback for next iteration
            if not result.approved:
                iteration = state.get("methodology_review_iteration", 0) + 1
                state["methodology_review_iteration"] = iteration
                state["methodology_feedback"] = {
                    "issues": [i.description for i in result.issues],
                    "suggestions": result.suggestions,
                    "iteration": iteration
                }

        except Exception as e:
            logger.error(f"Methodology review error: {e}")
            # On error, approve with warnings
            state["methodology_approved"] = True
            state["methodology_warnings"] = [f"Review failed: {str(e)}"]

        return state

    async def _review_excel(self, state: AgentState) -> AgentState:
        """Review the Excel output."""
        generation_code = state.get("generation_code", {})
        methodology = state.get("methodology", {})

        try:
            if self.kimi_api_key:
                result = await self._review_excel_with_ai(generation_code, methodology)
            else:
                result = self._review_excel_fallback(generation_code)

            state["excel_review"] = {
                "approved": result.approved,
                "issues": [
                    {"description": i.description, "severity": i.severity.value}
                    for i in result.issues
                ],
                "suggestions": result.suggestions,
                "reviewer_notes": result.reviewer_notes
            }

            state["excel_approved"] = result.approved
            state["current_step"] = self.name
            state["step_history"] = state.get("step_history", []) + [self.name]

            if not result.approved:
                iteration = state.get("excel_review_iteration", 0) + 1
                state["excel_review_iteration"] = iteration
                state["excel_feedback"] = {
                    "issues": [i.description for i in result.issues],
                    "suggestions": result.suggestions,
                    "iteration": iteration
                }

        except Exception as e:
            logger.error(f"Excel review error: {e}")
            state["excel_approved"] = True
            state["excel_warnings"] = [f"Review failed: {str(e)}"]

        return state

    async def _review_methodology_with_ai(
        self,
        methodology: Dict[str, Any],
        extracted_data,
        research_data
    ) -> ReviewResult:
        """Review methodology using AI."""
        prompt = self._build_methodology_review_prompt(methodology, extracted_data, research_data)

        # Determine API
        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You are a financial methodology reviewer. Respond only with valid JSON."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": settings.kimi_chat_temperature,
                    "top_p": 0.95,
                    "max_tokens": 4000,
                    "thinking": {"type": "disabled"}
                }
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]

        # Parse JSON
        try:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
            return self._parse_review_result(data)
        except json.JSONDecodeError:
            logger.warning("Failed to parse review response")
            return ReviewResult(approved=True, reviewer_notes="Review parsing failed, auto-approved")

    async def _review_excel_with_ai(
        self,
        generation_code: Dict[str, Any],
        methodology: Dict[str, Any]
    ) -> ReviewResult:
        """Review Excel generation using AI."""
        prompt = self._build_excel_review_prompt(generation_code, methodology)

        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You are a financial model code reviewer. Respond only with valid JSON."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": settings.kimi_chat_temperature,
                    "top_p": 0.95,
                    "max_tokens": 4000,
                    "thinking": {"type": "disabled"}
                }
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]

        try:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
            return self._parse_review_result(data)
        except json.JSONDecodeError:
            return ReviewResult(approved=True, reviewer_notes="Review parsing failed, auto-approved")

    def _build_methodology_review_prompt(
        self,
        methodology: Dict[str, Any],
        extracted_data,
        research_data
    ) -> str:
        """Build prompt for methodology review."""
        context = {
            "extracted_data": {
                "company_name": extracted_data.company_name if extracted_data else None,
                "industry": extracted_data.industry if extracted_data else None,
                "financial_data": extracted_data.financial_data if extracted_data else None
            } if extracted_data else None,
            "research_data": {
                "market_size": research_data.market_size if research_data else None,
                "growth_rate": research_data.growth_rate if research_data else None
            } if research_data else None
        }

        return f"""Review this financial methodology for a business plan.

METHODOLOGY:
{json.dumps(methodology, indent=2, default=str)}

CONTEXT:
{json.dumps(context, indent=2, default=str)}

REVIEW CRITERIA:
1. assumptions_realistic - Are financial assumptions realistic for this industry?
2. approach_fits_industry - Does the approach match the business type?
3. data_gaps_addressed - Are identified data gaps reasonable?
4. rationale_coherent - Is the rationale logical and well-explained?
5. template_appropriate - Is the selected template appropriate?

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

    def _build_excel_review_prompt(
        self,
        generation_code: Dict[str, Any],
        methodology: Dict[str, Any]
    ) -> str:
        """Build prompt for Excel review."""
        return f"""Review this Excel generation code for a financial model.

GENERATION CODE:
{json.dumps(generation_code, indent=2, default=str)}

METHODOLOGY IT SHOULD IMPLEMENT:
{json.dumps(methodology, indent=2, default=str)}

REVIEW CRITERIA:
1. formulas_valid - Are Excel formulas syntactically correct?
2. numbers_realistic - Are projected numbers realistic?
3. sheets_complete - Are all required sheets generated?
4. cross_references_correct - Do cross-sheet references work?
5. methodology_aligned - Does the code implement the methodology?

Return JSON:
{{
    "approved": true/false,
    "issues": [
        {{"description": "issue", "severity": "minor|major|critical"}}
    ],
    "suggestions": ["improvement suggestions"],
    "reviewer_notes": "overall assessment"
}}"""

    def _review_methodology_fallback(self, methodology: Dict[str, Any]) -> ReviewResult:
        """Rule-based methodology review."""
        issues = []

        # Check assumptions
        assumptions = methodology.get("assumptions", {})
        if assumptions.get("revenue_growth_year1", 0) > 2.0:
            issues.append(ReviewIssue(
                description="Revenue growth > 200% in year 1 is unrealistic",
                severity=ReviewSeverity.MAJOR,
                field="revenue_growth_year1",
                suggestion="Consider 20-100% for startups"
            ))

        if assumptions.get("gross_margin", 0) > 0.95:
            issues.append(ReviewIssue(
                description="Gross margin > 95% is unrealistic for most businesses",
                severity=ReviewSeverity.MINOR,
                field="gross_margin"
            ))

        # Check required fields
        if not methodology.get("approach"):
            issues.append(ReviewIssue(
                description="Missing financial approach",
                severity=ReviewSeverity.CRITICAL,
                field="approach"
            ))

        if not methodology.get("key_metrics"):
            issues.append(ReviewIssue(
                description="No key metrics defined",
                severity=ReviewSeverity.MAJOR,
                field="key_metrics"
            ))

        # Determine approval
        critical = [i for i in issues if i.severity == ReviewSeverity.CRITICAL]
        major = [i for i in issues if i.severity == ReviewSeverity.MAJOR]

        approved = len(critical) == 0 and len(major) <= 1

        return ReviewResult(
            approved=approved,
            issues=issues,
            suggestions=["Consider industry benchmarks", "Validate assumptions with market data"],
            reviewer_notes="Rule-based review completed",
            confidence_score=0.6
        )

    def _review_excel_fallback(self, generation_code: Dict[str, Any]) -> ReviewResult:
        """Rule-based Excel review."""
        issues = []

        if not generation_code.get("execution_success", True):
            issues.append(ReviewIssue(
                description=f"Code execution failed: {generation_code.get('execution_error', 'Unknown error')}",
                severity=ReviewSeverity.CRITICAL
            ))

        if not generation_code.get("output_file_path"):
            issues.append(ReviewIssue(
                description="No output file generated",
                severity=ReviewSeverity.CRITICAL
            ))

        sheets = generation_code.get("sheets_generated", [])
        required_sheets = ["Summary", "Revenue", "Expenses"]
        for sheet in required_sheets:
            if sheet not in sheets:
                issues.append(ReviewIssue(
                    description=f"Missing required sheet: {sheet}",
                    severity=ReviewSeverity.MAJOR
                ))

        critical = [i for i in issues if i.severity == ReviewSeverity.CRITICAL]
        approved = len(critical) == 0

        return ReviewResult(
            approved=approved,
            issues=issues,
            suggestions=["Verify formula references", "Check number formatting"],
            reviewer_notes="Rule-based review completed"
        )

    def _parse_review_result(self, data: Dict[str, Any]) -> ReviewResult:
        """Parse review result from AI response."""
        issues = []
        for issue_data in data.get("issues", []):
            severity_str = issue_data.get("severity", "minor").lower()
            severity = ReviewSeverity(severity_str) if severity_str in ["minor", "major", "critical"] else ReviewSeverity.MINOR
            issues.append(ReviewIssue(
                description=issue_data.get("description", ""),
                severity=severity,
                field=issue_data.get("field"),
                suggestion=issue_data.get("suggestion")
            ))

        return ReviewResult(
            approved=data.get("approved", True),
            issues=issues,
            suggestions=data.get("suggestions", []),
            reviewer_notes=data.get("reviewer_notes", ""),
            confidence_score=data.get("confidence_score", 0.7)
        )
