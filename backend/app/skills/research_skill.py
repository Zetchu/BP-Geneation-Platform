"""
Research Skill - Market research capabilities.

Extracted from data_acquisition_agent.py (_run_research_mode).
Provides tools for conducting AI-powered market research.
"""

from typing import Any, Dict, List, Optional
import logging
import json
import httpx

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.agents.base import ResearchData
from app.skills.kimi_builtin_skill import get_builtin_tools, is_kimi_provider

logger = logging.getLogger(__name__)


class ResearchSkill(BaseSkill):
    """Skill for AI-powered market research."""

    name = "research"
    description = "Conduct market research using AI — competitors, market size, trends, pricing"

    MIN_CONFIDENCE = 0.70

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="conduct_market_research",
            description="Conduct comprehensive market research for an industry and company",
            parameters=[
                ToolParameter(name="industry", type="string", description="Industry/sector to research"),
                ToolParameter(name="company_name", type="string", description="Company name for context"),
                ToolParameter(name="gaps", type="array", description="Specific data points to research",
                              required=False, items_type="string"),
                ToolParameter(name="context", type="object", description="Additional business context",
                              required=False),
            ],
            handler=self._conduct_market_research,
        ))

        self._add_tool(Tool(
            name="research_competitors",
            description="Research competitors in a specific industry",
            parameters=[
                ToolParameter(name="industry", type="string", description="Industry to research"),
                ToolParameter(name="company_name", type="string", description="Company name for context"),
                ToolParameter(name="count", type="integer", description="Number of competitors to find",
                              required=False, default=5),
            ],
            handler=self._research_competitors,
        ))

        self._add_tool(Tool(
            name="research_pricing",
            description="Research pricing benchmarks in an industry",
            parameters=[
                ToolParameter(name="industry", type="string", description="Industry to research"),
                ToolParameter(name="product_type", type="string", description="Type of product/service",
                              required=False),
            ],
            handler=self._research_pricing,
        ))

    def _get_api_config(self):
        """Get API configuration."""
        if settings.kimi_api_key:
            return settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model
        return None, None, None

    async def _call_ai(
        self,
        system_prompt: str,
        user_prompt: str,
        builtin_preset: str = "research",
    ) -> Dict[str, Any]:
        """Call AI API and return parsed JSON result.

        When using Kimi (Moonshot), includes built-in tools like $web_search
        so the model can perform real web searches for market data.
        """
        api_base, api_key, model = self._get_api_config()
        if not api_base:
            return {}

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "max_tokens": 4000,
            "thinking": {"type": "disabled"},
        }

        # Include Kimi built-in tools for real web search
        builtin_tools = get_builtin_tools(builtin_preset)
        if builtin_tools:
            payload["tools"] = builtin_tools

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]
        try:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]
            return json.loads(content)
        except json.JSONDecodeError:
            logger.warning("Failed to parse research response as JSON")
            return {"raw_response": content}

    async def _conduct_market_research(
        self,
        industry: str,
        company_name: str,
        gaps: Optional[List[str]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        """Conduct comprehensive market research."""
        if not gaps:
            gaps = ["market_size", "growth_rate", "competitors", "industry_trends", "pricing_benchmarks"]

        context = context or {}
        context_info = ""
        if context:
            context_info = f"\nCompany: {context.get('company_name', company_name)}\nIndustry: {context.get('industry', industry)}\nDescription: {context.get('business_description', 'Not provided')}\n"

        prompt = f"""You are a market research analyst. Research the following:
{context_info}
Research these data points: {', '.join(gaps)}

Return JSON with this structure:
{{
    "market_size": {{"value": "string", "confidence": 0.0-1.0, "source": "string"}},
    "growth_rate": {{"value": "string", "confidence": 0.0-1.0, "source": "string"}},
    "competitors": [{{"name": "string", "description": "string", "confidence": 0.0-1.0}}],
    "industry_trends": [{{"trend": "string", "impact": "string", "confidence": 0.0-1.0}}],
    "pricing_benchmarks": {{"typical_range": "string", "factors": [], "confidence": 0.0-1.0}}
}}

Be realistic with confidence levels (0.5-0.7 for estimates, 0.7-0.85 for known data)."""

        api_base, api_key, _ = self._get_api_config()
        if not api_base:
            return SkillResult.fail(
                "No research API is configured. Cannot conduct market research. "
                "Ask the user to provide market data directly, or configure the API key."
            )

        try:
            result = await self._call_ai(
                "You are a market research analyst. Respond only with valid JSON.",
                prompt,
            )

            # Build ResearchData-compatible output
            research = self._parse_research_result(result)

            # Calculate confidence
            sources = research.get("sources", [])
            avg_confidence = (
                sum(s.get("confidence", 0.5) for s in sources) / len(sources)
                if sources else 0.5
            )

            research["_provenance"] = "researched"

            if avg_confidence < self.MIN_CONFIDENCE:
                return SkillResult.partial(
                    data=research,
                    message=f"Market research completed with LOW confidence ({avg_confidence:.0%}). "
                            "Data should be verified with the user before use.",
                    errors=[f"Low confidence research ({avg_confidence:.0%})"],
                )

            return SkillResult.ok(
                data=research,
                message=f"Market research completed (confidence: {avg_confidence:.0%})",
            )

        except Exception as e:
            logger.error(f"Market research failed: {e}")
            return SkillResult.fail(f"Market research failed: {str(e)}")

    async def _research_competitors(
        self,
        industry: str,
        company_name: str,
        count: int = 5,
    ) -> SkillResult:
        prompt = f"""Research the top {count} competitors in the {industry} industry for a company called {company_name}.

Return JSON:
{{
    "competitors": [
        {{
            "name": "string",
            "description": "string",
            "strengths": ["string"],
            "weaknesses": ["string"],
            "estimated_market_share": "string",
            "confidence": 0.0-1.0
        }}
    ]
}}"""

        try:
            result = await self._call_ai(
                "You are a competitive analysis expert. Respond only with valid JSON.",
                prompt,
            )
            return SkillResult.ok(data=result, message=f"Found {len(result.get('competitors', []))} competitors")
        except Exception as e:
            return SkillResult.fail(f"Competitor research failed: {str(e)}")

    async def _research_pricing(
        self,
        industry: str,
        product_type: Optional[str] = None,
    ) -> SkillResult:
        product_info = f" for {product_type}" if product_type else ""
        prompt = f"""Research pricing benchmarks in the {industry} industry{product_info}.

Return JSON:
{{
    "pricing_benchmarks": {{
        "typical_range": "string",
        "pricing_models": ["string"],
        "factors": ["string"],
        "confidence": 0.0-1.0
    }}
}}"""

        try:
            result = await self._call_ai(
                "You are a pricing strategy expert. Respond only with valid JSON.",
                prompt,
            )
            return SkillResult.ok(data=result, message="Pricing research completed")
        except Exception as e:
            return SkillResult.fail(f"Pricing research failed: {str(e)}")

    def _parse_research_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Parse raw research result into structured data."""
        research: Dict[str, Any] = {"sources": []}

        if "market_size" in result:
            ms = result["market_size"]
            research["market_size"] = ms.get("value", "")
            research["sources"].append({
                "field": "market_size",
                "description": ms.get("source", "AI research"),
                "type": "market_research",
                "confidence": ms.get("confidence", 0.5),
            })

        if "growth_rate" in result:
            gr = result["growth_rate"]
            research["growth_rate"] = gr.get("value", "")
            research["sources"].append({
                "field": "growth_rate",
                "description": gr.get("source", "AI research"),
                "type": "market_research",
                "confidence": gr.get("confidence", 0.5),
            })

        if "competitors" in result:
            research["competitors"] = result["competitors"]

        if "industry_trends" in result:
            research["industry_trends"] = [
                t.get("trend", "") if isinstance(t, dict) else t
                for t in result["industry_trends"]
            ]

        if "pricing_benchmarks" in result:
            research["pricing_benchmarks"] = result["pricing_benchmarks"]

        return research

