"""
Kimi Built-in Tools Skill - Moonshot API server-side tool integration.

Moonshot's Kimi API provides built-in tools that execute server-side:
- $web_search: Real-time web search with domain filtering
- $rethink: Chain-of-thought reasoning / planning
- $memory: Key-value memory storage with TTL
- $excel: Excel/CSV file analysis (groupby, filter, pipe, etc.)
- $code_runner: Sandboxed Python code execution

These tools are included in the API request's `tools` array using
the "builtin_function" type. The API handles their execution
transparently — the client gets an enriched response.

When using OpenAI as a fallback, built-in tools are not included
(they are Moonshot-specific).
"""

from typing import Any, Dict, List, Optional
import logging

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Moonshot built-in tool definitions (API format)
# ---------------------------------------------------------------------------

BUILTIN_WEB_SEARCH = {
    "type": "builtin_function",
    "function": {
        "name": "$web_search",
    },
}

BUILTIN_WEB_SEARCH_FINANCE = {
    "type": "builtin_function",
    "function": {
        "name": "$web_search",
        "parameters": {
            "search_domains": ["finance"],
        },
    },
}

BUILTIN_WEB_SEARCH_ACADEMIC = {
    "type": "builtin_function",
    "function": {
        "name": "$web_search",
        "parameters": {
            "search_domains": ["academic"],
        },
    },
}

BUILTIN_RETHINK = {
    "type": "builtin_function",
    "function": {
        "name": "$rethink",
    },
}

BUILTIN_MEMORY = {
    "type": "builtin_function",
    "function": {
        "name": "$memory",
    },
}

BUILTIN_EXCEL = {
    "type": "builtin_function",
    "function": {
        "name": "$excel",
    },
}

BUILTIN_CODE_RUNNER = {
    "type": "builtin_function",
    "function": {
        "name": "$code_runner",
    },
}


# ---------------------------------------------------------------------------
# Preset tool bundles for common use cases
# ---------------------------------------------------------------------------

# NOTE: As of 2026-03, only $web_search is supported by the Moonshot
# chat/completions API.  The other built-in tools ($rethink, $memory,
# $excel, $code_runner) return "unexpected builtin function" errors.
# They are kept defined above for future compatibility but are NOT
# included in any preset sent to the API.

_PRESETS: Dict[str, List[Dict[str, Any]]] = {
    "chat": [BUILTIN_WEB_SEARCH],
    "research": [BUILTIN_WEB_SEARCH],
    "financial_analysis": [BUILTIN_WEB_SEARCH_FINANCE],
    "code_generation": [],  # $code_runner not yet supported
    "excel_generation": [],  # $code_runner, $excel not yet supported
    "full": [BUILTIN_WEB_SEARCH],
}


# ---------------------------------------------------------------------------
# Public helper functions
# ---------------------------------------------------------------------------

def is_kimi_provider() -> bool:
    """Check if the current API provider is Kimi (Moonshot)."""
    return bool(settings.kimi_api_key)


def get_builtin_tools(preset: str = "chat") -> List[Dict[str, Any]]:
    """
    Get Kimi built-in tool definitions for a given preset.

    Only returns tools when the provider is Kimi (Moonshot).
    Returns an empty list when using OpenAI or no API key.

    Presets:
        - "chat": web_search + rethink (for general chat)
        - "research": web_search (general + finance) + rethink
        - "financial_analysis": finance search + rethink + excel
        - "code_generation": code_runner + rethink
        - "excel_generation": code_runner + excel + rethink
        - "full": all built-in tools
    """
    if not is_kimi_provider():
        return []
    return _PRESETS.get(preset, _PRESETS["chat"])


def is_builtin_tool_call(tool_name: str) -> bool:
    """Check if a tool call is for a Kimi built-in tool ($-prefixed)."""
    return tool_name.startswith("$")


def get_individual_builtin(name: str) -> Optional[Dict[str, Any]]:
    """
    Get a single built-in tool definition by name.

    Accepts both "$web_search" and "web_search" formats.
    """
    canonical = name if name.startswith("$") else f"${name}"
    mapping = {
        "$web_search": BUILTIN_WEB_SEARCH,
        "$rethink": BUILTIN_RETHINK,
        "$memory": BUILTIN_MEMORY,
        "$excel": BUILTIN_EXCEL,
        "$code_runner": BUILTIN_CODE_RUNNER,
    }
    return mapping.get(canonical)


# ---------------------------------------------------------------------------
# Skill class (for SkillRegistry integration)
# ---------------------------------------------------------------------------

class KimiBuiltinSkill(BaseSkill):
    """
    Skill that provides metadata about Kimi's built-in tools.

    The actual tool execution happens server-side in the Moonshot API.
    This skill exposes informational tools so the SkillRegistry knows
    about the built-in capabilities and agents can query availability.
    """

    name = "kimi_builtin"
    description = "Kimi/Moonshot built-in tools: web search, code runner, Excel analysis, reasoning, memory"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="get_available_builtin_tools",
            description="List available Kimi built-in tools and their status",
            parameters=[
                ToolParameter(
                    name="preset",
                    type="string",
                    description="Preset bundle: chat, research, financial_analysis, code_generation, excel_generation, full",
                    required=False,
                ),
            ],
            handler=self._list_builtin_tools,
        ))

    async def _list_builtin_tools(
        self,
        preset: str = "full",
    ) -> SkillResult:
        """List available built-in tools and their status."""
        available = is_kimi_provider()
        tools = get_builtin_tools(preset) if available else []

        tool_names = [
            t["function"]["name"] for t in tools
        ] if tools else []

        all_tools = {
            "$web_search": "Real-time web search with domain filtering",
            "$rethink": "Chain-of-thought reasoning and planning",
            "$memory": "Key-value memory storage with TTL",
            "$excel": "Excel/CSV file analysis (groupby, filter, etc.)",
            "$code_runner": "Sandboxed Python code execution",
        }

        data = {
            "provider": "kimi" if available else "none",
            "builtin_available": available,
            "preset": preset,
            "active_tools": tool_names,
            "all_tools": all_tools,
        }

        if available:
            return SkillResult.ok(
                data=data,
                message=f"Kimi built-in tools available: {', '.join(tool_names)}",
            )
        return SkillResult.partial(
            data=data,
            message="Kimi built-in tools not available (no API key configured)",
        )
