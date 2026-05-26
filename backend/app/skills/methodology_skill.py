"""
Methodology Skill - Financial modeling approach determination.

Extracted from methodology_builder.py.
Classifies business type and builds financial methodology with assumptions.
"""

from typing import Any, Dict, List, Optional
import logging
import json
import httpx

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.skills.kimi_builtin_skill import get_builtin_tools

logger = logging.getLogger(__name__)

# Template configurations by business type
TEMPLATES = {
    "saas": {
        "key_metrics": ["MRR", "ARR", "churn_rate", "CAC", "LTV", "LTV_CAC_ratio"],
        "gross_margin": 0.70,
        "operating_margin": 0.15,
        "approach": "3_statement_saas",
    },
    "startup": {
        "key_metrics": ["burn_rate", "runway", "growth_rate", "user_acquisition_cost"],
        "gross_margin": 0.50,
        "operating_margin": -0.20,
        "approach": "startup_financial_model",
    },
    "retail": {
        "key_metrics": ["inventory_turnover", "same_store_sales", "gross_margin", "foot_traffic"],
        "gross_margin": 0.35,
        "operating_margin": 0.08,
        "approach": "retail_model",
    },
    "manufacturing": {
        "key_metrics": ["utilization_rate", "unit_cost", "yield_rate", "capacity"],
        "gross_margin": 0.30,
        "operating_margin": 0.12,
        "approach": "manufacturing_model",
    },
    "services": {
        "key_metrics": ["utilization_rate", "bill_rate", "project_margin", "revenue_per_employee"],
        "gross_margin": 0.60,
        "operating_margin": 0.20,
        "approach": "services_model",
    },
}


class MethodologySkill(BaseSkill):
    """Skill for determining financial modeling approach and assumptions."""

    name = "methodology"
    description = "Classify business type, build financial methodology, identify data gaps"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="classify_business",
            description="Classify a business into a type (saas, startup, retail, manufacturing, services)",
            parameters=[
                ToolParameter(name="industry", type="string", description="Industry/sector"),
                ToolParameter(name="business_model", type="string", description="How the business makes money"),
                ToolParameter(name="description", type="string", description="Business description",
                              required=False),
            ],
            handler=self._classify_business,
        ))

        self._add_tool(Tool(
            name="build_methodology",
            description="Build a complete financial methodology with assumptions and key metrics",
            parameters=[
                ToolParameter(name="context", type="object",
                              description="Business context including industry, model, extracted/research data"),
                ToolParameter(name="revision_feedback", type="object",
                              description="Feedback from a prior review iteration", required=False),
            ],
            handler=self._build_methodology,
        ))

        self._add_tool(Tool(
            name="identify_data_gaps",
            description="Identify missing data that would improve the financial methodology",
            parameters=[
                ToolParameter(name="context", type="object",
                              description="Current business context with available data"),
            ],
            handler=self._identify_data_gaps,
        ))

    def _get_api_config(self):
        if settings.kimi_api_key:
            return settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model
        return None, None, None

    async def _classify_business(
        self,
        industry: str,
        business_model: str,
        description: Optional[str] = None,
    ) -> SkillResult:
        """Classify a business into a template type."""
        bm = business_model.lower()
        ind = industry.lower()

        if any(t in bm or t in ind for t in ("saas", "subscription", "software")):
            template_type = "saas"
        elif any(t in ind for t in ("retail", "e-commerce", "ecommerce", "store")):
            template_type = "retail"
        elif any(t in ind for t in ("manufacturing", "production", "factory")):
            template_type = "manufacturing"
        elif any(t in ind for t in ("consulting", "agency", "professional services")):
            template_type = "services"
        else:
            template_type = "startup"

        template = TEMPLATES[template_type]
        return SkillResult.ok(
            data={
                "template_type": template_type,
                "approach": template["approach"],
                "key_metrics": template["key_metrics"],
                "gross_margin": template["gross_margin"],
                "operating_margin": template["operating_margin"],
            },
            message=f"Classified as {template_type}",
        )

    async def _build_methodology(
        self,
        context: Dict[str, Any],
        revision_feedback: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        """Build a complete financial methodology."""
        api_base, api_key, model = self._get_api_config()

        if api_base:
            try:
                methodology = await self._build_with_ai(
                    context, revision_feedback, api_base, api_key, model
                )
                methodology["_assumptions_provenance"] = "ai_generated"
                methodology["_requires_user_confirmation"] = True
                return SkillResult.ok(data=methodology, message="Methodology built with AI — assumptions require user confirmation")
            except Exception as e:
                logger.error(f"AI methodology build failed: {e}")

        # Fallback to rule-based — clearly mark as defaults
        methodology = self._build_fallback(context)
        return SkillResult.partial(
            data=methodology,
            message="Methodology built with DEFAULT assumptions (rule-based). "
                    "These are industry-average estimates and MUST be confirmed by the user before use.",
            errors=["Default template assumptions — not validated against actual business data"],
        )

    async def _build_with_ai(
        self,
        context: Dict[str, Any],
        revision_feedback: Optional[Dict[str, Any]],
        api_base: str,
        api_key: str,
        model: str,
    ) -> Dict[str, Any]:
        feedback_section = ""
        if revision_feedback:
            feedback_section = f"""
REVISION REQUIRED — Previous methodology was not approved:
Issues: {revision_feedback.get('issues', [])}
Suggestions: {revision_feedback.get('suggestions', [])}
Iteration: {revision_feedback.get('iteration', 1)}

Please address these issues in your revised methodology.
"""

        prompt = f"""You are a financial modeling expert. Analyze this business and determine the appropriate financial methodology.

BUSINESS CONTEXT:
{json.dumps(context, indent=2, default=str)}

{feedback_section}

DETERMINE:
1. Business model classification (saas, startup, retail, manufacturing, services)
2. Appropriate financial modeling approach
3. Key metrics for this business type
4. Financial assumptions (revenue growth, margins, costs)
5. Data gaps that need to be filled

Return JSON:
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
    "key_metrics": ["metric1", "metric2"],
    "rationale": "explanation",
    "data_gaps": ["gap1", "gap2"],
    "confidence_score": 0.0
}}

Be realistic with assumptions based on industry benchmarks."""

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a financial modeling expert. Respond only with valid JSON."},
                {"role": "user", "content": prompt},
            ],
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 2000,
        }

        # Include $web_search + $rethink for industry benchmark lookup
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

    def _build_fallback(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Rule-based methodology building."""
        business_model = context.get("business_model", "").lower()
        industry = context.get("industry", "").lower()

        template_type = "startup"
        if any(t in business_model or t in industry for t in ("saas", "subscription", "software")):
            template_type = "saas"
        elif any(t in industry for t in ("retail", "e-commerce", "ecommerce", "store")):
            template_type = "retail"
        elif any(t in industry for t in ("manufacturing", "production", "factory")):
            template_type = "manufacturing"
        elif any(t in industry for t in ("consulting", "agency", "professional services")):
            template_type = "services"

        tmpl = TEMPLATES.get(template_type, TEMPLATES["startup"])

        return {
            "approach": tmpl["approach"],
            "template_type": template_type,
            "assumptions": {
                "revenue_growth_year1": 0.50 if template_type == "startup" else 0.20,
                "revenue_growth_year2": 0.30 if template_type == "startup" else 0.15,
                "revenue_growth_year3": 0.20 if template_type == "startup" else 0.10,
                "gross_margin": tmpl["gross_margin"],
                "operating_margin": tmpl["operating_margin"],
                "tax_rate": 0.25,
                "capex_percent_revenue": 0.05,
            },
            "key_metrics": tmpl["key_metrics"],
            "rationale": f"Selected {template_type} template based on industry and business model. "
                         "These are DEFAULT assumptions based on industry averages and must be confirmed.",
            "data_gaps": ["Specific revenue figures", "Detailed cost breakdown", "Market validation data"],
            "confidence_score": 0.5,
            "_assumptions_provenance": "default_template",
            "_requires_user_confirmation": True,
        }

    async def _identify_data_gaps(self, context: Dict[str, Any]) -> SkillResult:
        """Identify data gaps that affect methodology building."""
        gaps: List[Dict[str, Any]] = []

        if not context.get("industry"):
            gaps.append({"field": "industry", "type": "clarification",
                         "question": "What industry or sector is your business in?", "severity": "critical"})
        if not context.get("business_model"):
            gaps.append({"field": "business_model", "type": "clarification",
                         "question": "How does your business make money?", "severity": "critical"})
        if not context.get("market_size"):
            gaps.append({"field": "market_size", "type": "research", "severity": "high"})
        if not context.get("competitors"):
            gaps.append({"field": "competitors", "type": "research", "severity": "medium"})
        if not context.get("growth_rate"):
            gaps.append({"field": "growth_rate", "type": "research", "severity": "medium"})
        if not context.get("financial_data"):
            gaps.append({"field": "financial_history", "type": "document", "severity": "medium"})

        return SkillResult.ok(
            data={"gaps": gaps, "total": len(gaps)},
            message=f"Identified {len(gaps)} data gaps",
        )
