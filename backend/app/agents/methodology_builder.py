"""
Methodology Builder Agent - Determines financial modeling approach and assumptions.

This agent acts as a SUPERVISOR that can:
- Classify business model type
- Determine financial modeling approach
- Build key metrics and assumptions
- DYNAMICALLY REQUEST MORE DATA from DataAcquisitionAgent when gaps are found
- Coordinate with other agents via bidirectional communication

Supervisor Capabilities:
- Identify data gaps during methodology building
- Request additional research or document extraction
- Route to appropriate agents based on needs
"""

from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass, field
from enum import Enum
import logging
import json
import httpx

from app.agents.base import BaseAgent, AgentState
from app.core.config import settings

logger = logging.getLogger(__name__)


class SupervisorAction(str, Enum):
    """Actions the supervisor can take."""
    CONTINUE = "continue"  # Proceed with methodology building
    REQUEST_RESEARCH = "request_research"  # Request more market research
    REQUEST_DOC_EXTRACTION = "request_doc_extraction"  # Request document re-extraction
    CLARIFY_WITH_USER = "clarify_with_user"  # Ask user for clarification
    COMPLETE = "complete"  # Methodology is complete


@dataclass
class MethodologyOutput:
    """Output from methodology builder."""
    approach: str = ""
    template_type: str = "startup"
    assumptions: Dict[str, Any] = field(default_factory=dict)
    key_metrics: List[str] = field(default_factory=list)
    rationale: str = ""
    data_gaps: List[str] = field(default_factory=list)
    confidence_score: float = 0.7


@dataclass
class SupervisorDecision:
    """Decision from supervisor analysis."""
    action: SupervisorAction
    next_step: str = ""
    research_queries: List[str] = field(default_factory=list)
    doc_sections: List[str] = field(default_factory=list)
    clarification_questions: List[str] = field(default_factory=list)
    reason: str = ""


class MethodologyBuilderAgent(BaseAgent):
    """
    Supervisor agent for determining financial modeling approach and assumptions.

    Acts as a supervisor that can:
    - Classify business and select methodology
    - Identify data gaps and request more data from DataAcquisitionAgent
    - Coordinate with other agents via callbacks
    """

    name = "methodology_builder"
    description = "Supervisor agent for financial methodology and data coordination"

    # Minimum confidence threshold to proceed without more data
    MIN_CONFIDENCE_THRESHOLD = 0.6

    # Maximum data request iterations
    MAX_DATA_REQUESTS = 3

    # Template configurations by business type
    TEMPLATES = {
        "saas": {
            "key_metrics": ["MRR", "ARR", "churn_rate", "CAC", "LTV", "LTV_CAC_ratio"],
            "gross_margin": 0.70,
            "operating_margin": 0.15,
            "approach": "3_statement_saas"
        },
        "startup": {
            "key_metrics": ["burn_rate", "runway", "growth_rate", "user_acquisition_cost"],
            "gross_margin": 0.50,
            "operating_margin": -0.20,
            "approach": "startup_financial_model"
        },
        "retail": {
            "key_metrics": ["inventory_turnover", "same_store_sales", "gross_margin", "foot_traffic"],
            "gross_margin": 0.35,
            "operating_margin": 0.08,
            "approach": "retail_model"
        },
        "manufacturing": {
            "key_metrics": ["utilization_rate", "unit_cost", "yield_rate", "capacity"],
            "gross_margin": 0.30,
            "operating_margin": 0.12,
            "approach": "manufacturing_model"
        },
        "services": {
            "key_metrics": ["utilization_rate", "bill_rate", "project_margin", "revenue_per_employee"],
            "gross_margin": 0.60,
            "operating_margin": 0.20,
            "approach": "services_model"
        }
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key

        # Callbacks for supervisor actions
        self._on_request_research: Optional[Callable] = None
        self._on_request_doc_extraction: Optional[Callable] = None
        self._on_clarify_with_user: Optional[Callable] = None

        # Track data request iterations
        self._data_request_count = 0

    def register_callbacks(
        self,
        on_request_research: Optional[Callable] = None,
        on_request_doc_extraction: Optional[Callable] = None,
        on_clarify_with_user: Optional[Callable] = None
    ) -> None:
        """Register callbacks for supervisor actions."""
        self._on_request_research = on_request_research
        self._on_request_doc_extraction = on_request_doc_extraction
        self._on_clarify_with_user = on_clarify_with_user

    def validate_input(self, state: AgentState) -> bool:
        """Validate we have enough context to build methodology."""
        extracted_data = state.get("extracted_data")
        intake_brief = state.get("intake_brief")
        return extracted_data is not None or intake_brief is not None

    async def process(self, state: AgentState) -> AgentState:
        """Build financial methodology based on business context.

        As a supervisor, this method can:
        1. Build methodology directly if data is sufficient
        2. Request more data from DataAcquisitionAgent if gaps are identified
        3. Clarify with user if business model is ambiguous
        """
        extracted_data = state.get("extracted_data")
        research_data = state.get("research_data")
        intake_brief = state.get("intake_brief", {})
        revision_feedback = state.get("methodology_feedback")

        # Gather context
        context = self._build_context(extracted_data, research_data, intake_brief)

        try:
            # SUPERVISOR DECISION: Analyze data sufficiency
            decision = await self._make_supervisor_decision(context, state)

            if decision.action == SupervisorAction.REQUEST_RESEARCH:
                # Request more research from DataAcquisitionAgent
                state["supervisor_action"] = "request_research"
                state["research_queries"] = decision.research_queries
                state["supervisor_reason"] = decision.reason
                state["next_step"] = "data_acquisition"

                if self._on_request_research:
                    await self._on_request_research(decision.research_queries)

                logger.info(f"Supervisor requesting research: {decision.research_queries}")
                return state

            elif decision.action == SupervisorAction.REQUEST_DOC_EXTRACTION:
                # Request document re-extraction
                state["supervisor_action"] = "request_doc_extraction"
                state["doc_sections"] = decision.doc_sections
                state["supervisor_reason"] = decision.reason
                state["next_step"] = "data_acquisition"

                if self._on_request_doc_extraction:
                    await self._on_request_doc_extraction(decision.doc_sections)

                logger.info(f"Supervisor requesting doc extraction: {decision.doc_sections}")
                return state

            elif decision.action == SupervisorAction.CLARIFY_WITH_USER:
                # Need user clarification
                state["supervisor_action"] = "clarify_with_user"
                state["clarification_questions"] = decision.clarification_questions
                state["requires_approval"] = True
                state["approval_message"] = "Please clarify: " + "; ".join(decision.clarification_questions)

                if self._on_clarify_with_user:
                    await self._on_clarify_with_user(decision.clarification_questions)

                return state

            # SUPERVISOR DECISION: Proceed with methodology building
            if self.kimi_api_key:
                methodology = await self._build_methodology_with_ai(
                    context,
                    revision_feedback
                )
            else:
                methodology = self._build_methodology_fallback(context)

            # Update state
            state["methodology"] = {
                "approach": methodology.approach,
                "template_type": methodology.template_type,
                "assumptions": methodology.assumptions,
                "key_metrics": methodology.key_metrics,
                "rationale": methodology.rationale,
                "data_gaps": methodology.data_gaps,
                "confidence_score": methodology.confidence_score
            }

            state["supervisor_action"] = "complete"
            state["current_step"] = self.name
            state["step_history"] = state.get("step_history", []) + [self.name]

        except Exception as e:
            logger.error(f"Methodology building error: {e}")
            state["error"] = f"Methodology building failed: {str(e)}"

        return state

    async def _make_supervisor_decision(
        self,
        context: Dict[str, Any],
        state: AgentState
    ) -> SupervisorDecision:
        """Make a supervisor decision about what action to take.

        Analyzes the available data and determines if:
        - More research is needed
        - Documents need re-extraction
        - User clarification is required
        - We can proceed with methodology building
        """
        # Check if we've exceeded max data requests
        self._data_request_count = state.get("data_request_count", 0)
        if self._data_request_count >= self.MAX_DATA_REQUESTS:
            logger.info("Max data requests reached, proceeding with available data")
            return SupervisorDecision(
                action=SupervisorAction.CONTINUE,
                reason="Max data request iterations reached"
            )

        # Analyze data gaps
        gaps = self._identify_data_gaps(context)

        if not gaps:
            return SupervisorDecision(
                action=SupervisorAction.CONTINUE,
                reason="Sufficient data available"
            )

        # Categorize gaps
        research_gaps = []
        doc_gaps = []
        clarification_gaps = []

        for gap in gaps:
            gap_type = gap.get("type", "research")
            gap_field = gap.get("field", "")

            if gap_type == "research":
                research_gaps.append(gap_field)
            elif gap_type == "document":
                doc_gaps.append(gap_field)
            elif gap_type == "clarification":
                clarification_gaps.append(gap.get("question", f"Please clarify {gap_field}"))

        # Prioritize actions
        if clarification_gaps and self._data_request_count == 0:
            # Ask for clarification first (only on first iteration)
            return SupervisorDecision(
                action=SupervisorAction.CLARIFY_WITH_USER,
                clarification_questions=clarification_gaps[:3],  # Limit to 3 questions
                reason=f"Need clarification on: {', '.join(clarification_gaps[:3])}"
            )

        if research_gaps:
            # Request additional research
            queries = self._build_research_queries(research_gaps, context)
            state["data_request_count"] = self._data_request_count + 1
            return SupervisorDecision(
                action=SupervisorAction.REQUEST_RESEARCH,
                research_queries=queries,
                reason=f"Need research on: {', '.join(research_gaps)}"
            )

        if doc_gaps and state.get("documents"):
            # Request document re-extraction
            state["data_request_count"] = self._data_request_count + 1
            return SupervisorDecision(
                action=SupervisorAction.REQUEST_DOC_EXTRACTION,
                doc_sections=doc_gaps,
                reason=f"Need to extract from documents: {', '.join(doc_gaps)}"
            )

        # No critical gaps, proceed
        return SupervisorDecision(
            action=SupervisorAction.CONTINUE,
            reason="Minor gaps only, proceeding with available data"
        )

    def _identify_data_gaps(self, context: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Identify data gaps that affect methodology building."""
        gaps = []

        # Check for critical missing data
        if not context.get("industry"):
            gaps.append({
                "field": "industry",
                "type": "clarification",
                "question": "What industry or sector is your business in?",
                "severity": "critical"
            })

        if not context.get("business_model"):
            gaps.append({
                "field": "business_model",
                "type": "clarification",
                "question": "How does your business make money?",
                "severity": "critical"
            })

        # Check for research data gaps
        if not context.get("market_size"):
            gaps.append({
                "field": "market_size",
                "type": "research",
                "severity": "high"
            })

        if not context.get("competitors"):
            gaps.append({
                "field": "competitors",
                "type": "research",
                "severity": "medium"
            })

        if not context.get("growth_rate"):
            gaps.append({
                "field": "growth_rate",
                "type": "research",
                "severity": "medium"
            })

        # Check for financial data gaps
        if not context.get("financial_data"):
            gaps.append({
                "field": "financial_history",
                "type": "document",
                "severity": "medium"
            })

        return gaps

    def _build_research_queries(
        self,
        gaps: List[str],
        context: Dict[str, Any]
    ) -> List[str]:
        """Build specific research queries for identified gaps."""
        queries = []
        industry = context.get("industry", "general")
        company = context.get("company_name", "the company")

        for gap in gaps:
            if gap == "market_size":
                queries.append(f"Market size and TAM/SAM/SOM for {industry} industry")
            elif gap == "competitors":
                queries.append(f"Top 5 competitors in {industry} industry for {company}")
            elif gap == "growth_rate":
                queries.append(f"Industry growth rate and trends for {industry}")
            elif gap == "pricing_benchmarks":
                queries.append(f"Pricing benchmarks and models in {industry}")
            else:
                queries.append(f"Research {gap} for {industry} industry")

        return queries

    def _build_context(
        self,
        extracted_data,
        research_data,
        intake_brief: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Build context dictionary from available data."""
        context = {
            "industry": intake_brief.get("industry", "general"),
            "business_model": intake_brief.get("business_model", ""),
            "business_description": intake_brief.get("business_description", ""),
            "funding_target": intake_brief.get("funding_target"),
            "current_stage": intake_brief.get("current_stage", "startup"),
        }

        if extracted_data:
            context.update({
                "company_name": extracted_data.company_name,
                "industry": extracted_data.industry or context["industry"],
                "financial_data": extracted_data.financial_data,
                "market_data": extracted_data.market_data
            })

        if research_data:
            context.update({
                "market_size": research_data.market_size,
                "growth_rate": research_data.growth_rate,
                "competitors": research_data.competitors,
                "pricing_benchmarks": research_data.pricing_benchmarks
            })

        return context

    async def _build_methodology_with_ai(
        self,
        context: Dict[str, Any],
        revision_feedback: Optional[Dict[str, Any]] = None
    ) -> MethodologyOutput:
        """Build methodology using AI."""
        prompt = self._build_methodology_prompt(context, revision_feedback)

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
                        {"role": "system", "content": "You are a financial modeling expert. Respond only with valid JSON."},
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

        # Parse JSON
        try:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
            return MethodologyOutput(
                approach=data.get("approach", "startup_financial_model"),
                template_type=data.get("template_type", "startup"),
                assumptions=data.get("assumptions", {}),
                key_metrics=data.get("key_metrics", []),
                rationale=data.get("rationale", ""),
                data_gaps=data.get("data_gaps", []),
                confidence_score=data.get("confidence_score", 0.7)
            )
        except json.JSONDecodeError:
            logger.warning("Failed to parse methodology response")
            return self._build_methodology_fallback(context)

    def _build_methodology_prompt(
        self,
        context: Dict[str, Any],
        revision_feedback: Optional[Dict[str, Any]] = None
    ) -> str:
        """Build the methodology prompt."""
        feedback_section = ""
        if revision_feedback:
            feedback_section = f"""
REVISION REQUIRED - Previous methodology was not approved:
Issues: {revision_feedback.get('issues', [])}
Suggestions: {revision_feedback.get('suggestions', [])}
Iteration: {revision_feedback.get('iteration', 1)}

Please address these issues in your revised methodology.
"""

        return f"""You are a financial modeling expert. Analyze this business and determine the appropriate financial methodology.

BUSINESS CONTEXT:
{json.dumps(context, indent=2, default=str)}

{feedback_section}

DETERMINE:
1. Business model classification (saas, startup, retail, manufacturing, services)
2. Appropriate financial modeling approach
3. Key metrics for this business type
4. Financial assumptions (revenue growth, margins, costs)
5. Data gaps that need to be filled

Return JSON in this format:
{{
    "approach": "string describing the financial modeling approach",
    "template_type": "saas|startup|retail|manufacturing|services",
    "assumptions": {{
        "revenue_growth_year1": 0.0,
        "revenue_growth_year2": 0.0,
        "revenue_growth_year3": 0.0,
        "gross_margin": 0.0,
        "operating_margin": 0.0,
        "cac": 0.0,
        "ltv": 0.0,
        "churn_rate": 0.0,
        "tax_rate": 0.25,
        "capex_percent_revenue": 0.0
    }},
    "key_metrics": ["metric1", "metric2", "metric3"],
    "rationale": "explanation of why this approach was chosen",
    "data_gaps": ["missing data point 1", "missing data point 2"],
    "confidence_score": 0.0 to 1.0
}}

Be realistic with assumptions based on industry benchmarks."""

    def _build_methodology_fallback(self, context: Dict[str, Any]) -> MethodologyOutput:
        """Build methodology using rule-based fallback."""
        # Classify business type
        business_model = context.get("business_model", "").lower()
        industry = context.get("industry", "").lower()

        template_type = "startup"  # Default

        if any(term in business_model or term in industry for term in ["saas", "subscription", "software"]):
            template_type = "saas"
        elif any(term in industry for term in ["retail", "e-commerce", "ecommerce", "store"]):
            template_type = "retail"
        elif any(term in industry for term in ["manufacturing", "production", "factory"]):
            template_type = "manufacturing"
        elif any(term in industry for term in ["consulting", "agency", "professional services"]):
            template_type = "services"

        # Get template config
        template = self.TEMPLATES.get(template_type, self.TEMPLATES["startup"])

        return MethodologyOutput(
            approach=template["approach"],
            template_type=template_type,
            assumptions={
                "revenue_growth_year1": 0.50 if template_type == "startup" else 0.20,
                "revenue_growth_year2": 0.30 if template_type == "startup" else 0.15,
                "revenue_growth_year3": 0.20 if template_type == "startup" else 0.10,
                "gross_margin": template["gross_margin"],
                "operating_margin": template["operating_margin"],
                "tax_rate": 0.25,
                "capex_percent_revenue": 0.05
            },
            key_metrics=template["key_metrics"],
            rationale=f"Selected {template_type} template based on industry and business model",
            data_gaps=["Specific revenue figures", "Detailed cost breakdown", "Market validation data"],
            confidence_score=0.5
        )
