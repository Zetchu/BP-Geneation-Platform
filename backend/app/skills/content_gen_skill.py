"""
Content Generation Skill - Business plan section writing.

Provides tools for generating, improving, and summarizing BP content.
This is a new skill that consolidates content generation logic previously
scattered in the UserInterfaceAgent.
"""

from typing import Any, Dict, List, Optional
import logging
import json
import httpx

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.skills.kimi_builtin_skill import get_builtin_tools

logger = logging.getLogger(__name__)

# Section templates for content generation
SECTION_PROMPTS = {
    "executive-summary": "Write a compelling executive summary for this business plan.",
    "problem-solution": "Describe the problem being solved and the proposed solution.",
    "market-analysis": "Provide a detailed market analysis including TAM/SAM/SOM, trends, and competitive landscape.",
    "business-model": "Explain how this business makes money — revenue streams, pricing, and unit economics.",
    "go-to-market": "Outline the go-to-market strategy including channels, partnerships, and launch plan.",
    "team": "Describe the founding team, their relevant experience, and key hires needed.",
    "financials": "Present the financial projections, assumptions, and key metrics.",
    "funding-request": "Detail the funding request — amount, use of funds, and expected milestones.",
}

BP_SECTIONS = list(SECTION_PROMPTS.keys())


class ContentGenSkill(BaseSkill):
    """Skill for generating and improving business plan content."""

    name = "content_gen"
    description = "Generate, improve, and summarize business plan section content"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="generate_section_content",
            description="Generate content for a specific business plan section",
            parameters=[
                ToolParameter(
                    name="section_slug", type="string",
                    description="Section to generate content for",
                    enum=BP_SECTIONS,
                ),
                ToolParameter(name="context", type="object",
                              description="Business context (industry, company, research data, etc.)"),
                ToolParameter(name="existing_content", type="string",
                              description="Existing content to build upon", required=False),
            ],
            handler=self._generate_section_content,
        ))

        self._add_tool(Tool(
            name="improve_section",
            description="Improve existing business plan section content based on feedback",
            parameters=[
                ToolParameter(name="section_slug", type="string", description="Section slug",
                              enum=BP_SECTIONS),
                ToolParameter(name="current_content", type="string", description="Current content"),
                ToolParameter(name="feedback", type="string", description="Improvement feedback/instructions"),
                ToolParameter(name="context", type="object",
                              description="Business context", required=False),
            ],
            handler=self._improve_section,
        ))

        self._add_tool(Tool(
            name="generate_executive_summary",
            description="Generate an executive summary from all existing BP sections",
            parameters=[
                ToolParameter(name="sections", type="object",
                              description="Dict of section_slug -> content for all available sections"),
                ToolParameter(name="context", type="object",
                              description="Business context", required=False),
            ],
            handler=self._generate_executive_summary,
        ))

    def _get_api_config(self):
        if settings.kimi_api_key:
            return settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model
        return None, None, None

    async def _call_ai(self, system_prompt: str, user_prompt: str, max_tokens: int = 2000) -> str:
        api_base, api_key, model = self._get_api_config()
        if not api_base:
            raise RuntimeError("No AI API configured")

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": max_tokens,
        }

        # Include $web_search + $rethink for richer content generation
        builtin_tools = get_builtin_tools("research")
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

        return result["choices"][0]["message"]["content"]

    async def _generate_section_content(
        self,
        section_slug: str,
        context: Dict[str, Any],
        existing_content: Optional[str] = None,
    ) -> SkillResult:
        section_instruction = SECTION_PROMPTS.get(section_slug, f"Write content for the {section_slug} section.")
        existing_note = ""
        if existing_content:
            existing_note = f"\n\nExisting content to build upon:\n{existing_content}\n\nImprove and expand on this content."

        prompt = f"""{section_instruction}

BUSINESS CONTEXT:
{json.dumps(context, indent=2, default=str)}
{existing_note}

Write in professional business plan format using markdown. Include:
- Clear headers (##)
- Key data points and metrics where relevant
- Actionable insights
- Professional tone

Return the content directly (no JSON wrapper)."""

        try:
            content = await self._call_ai(
                "You are an expert business plan writer. Write clear, professional, data-driven content.",
                prompt,
                max_tokens=3000,
            )
            return SkillResult.ok(
                data={"content": content, "section_slug": section_slug},
                message=f"Generated content for {section_slug}",
            )
        except RuntimeError:
            return SkillResult.fail("No AI API configured for content generation")
        except Exception as e:
            return SkillResult.fail(f"Content generation failed: {str(e)}")

    async def _improve_section(
        self,
        section_slug: str,
        current_content: str,
        feedback: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        context_info = ""
        if context:
            context_info = f"\n\nBUSINESS CONTEXT:\n{json.dumps(context, indent=2, default=str)}"

        prompt = f"""Improve this business plan section based on the feedback provided.

SECTION: {section_slug}

CURRENT CONTENT:
{current_content}

FEEDBACK / INSTRUCTIONS:
{feedback}
{context_info}

Rewrite the section incorporating the feedback. Return the improved content directly (no JSON wrapper)."""

        try:
            content = await self._call_ai(
                "You are an expert business plan writer. Improve content based on feedback.",
                prompt,
                max_tokens=3000,
            )
            return SkillResult.ok(
                data={"content": content, "section_slug": section_slug},
                message=f"Improved content for {section_slug}",
            )
        except RuntimeError:
            return SkillResult.fail("No AI API configured for content improvement")
        except Exception as e:
            return SkillResult.fail(f"Content improvement failed: {str(e)}")

    async def _generate_executive_summary(
        self,
        sections: Dict[str, str],
        context: Optional[Dict[str, Any]] = None,
    ) -> SkillResult:
        context_info = ""
        if context:
            context_info = f"\n\nBUSINESS CONTEXT:\n{json.dumps(context, indent=2, default=str)}"

        sections_text = "\n\n".join(
            f"### {slug.replace('-', ' ').title()}\n{content}"
            for slug, content in sections.items()
            if content
        )

        prompt = f"""Generate a compelling executive summary that synthesizes all the following business plan sections.

{sections_text}
{context_info}

The executive summary should:
1. Open with a strong value proposition
2. Summarize the problem and solution
3. Highlight market opportunity
4. Present key financial metrics
5. State the funding request (if applicable)
6. Close with a compelling call to action

Write in professional business plan format using markdown. Return the content directly."""

        try:
            content = await self._call_ai(
                "You are an expert business plan writer specializing in executive summaries.",
                prompt,
                max_tokens=2000,
            )
            return SkillResult.ok(
                data={"content": content, "section_slug": "executive-summary"},
                message="Executive summary generated",
            )
        except RuntimeError:
            return SkillResult.fail("No AI API configured")
        except Exception as e:
            return SkillResult.fail(f"Executive summary generation failed: {str(e)}")
