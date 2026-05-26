"""
Skills Layer - Base classes for the Goose-style skills architecture.

Skills are self-contained, reusable capability modules that any agent can invoke.
Each skill exposes tools (functions the LLM can call) following the MCP extension pattern.
"""

from abc import ABC, abstractmethod
from typing import Any, Callable, Coroutine, Dict, List, Optional
from dataclasses import dataclass, field
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class SkillStatus(str, Enum):
    """Execution status of a skill."""
    SUCCESS = "success"
    FAILURE = "failure"
    PARTIAL = "partial"


@dataclass
class ToolParameter:
    """Parameter definition for a tool."""
    name: str
    type: str  # "string", "integer", "number", "boolean", "object", "array"
    description: str
    required: bool = True
    default: Any = None
    enum: Optional[List[str]] = None
    items_type: Optional[str] = None  # for array params: type of each item (e.g. "string", "object")


@dataclass
class Tool:
    """A tool exposed by a skill — a function the LLM can call."""
    name: str
    description: str
    parameters: List[ToolParameter] = field(default_factory=list)
    handler: Optional[Callable[..., Coroutine]] = None

    def to_openai_function(self) -> Dict[str, Any]:
        """Convert to OpenAI function calling format."""
        properties = {}
        required = []
        for param in self.parameters:
            prop: Dict[str, Any] = {
                "type": param.type,
                "description": param.description,
            }
            if param.type == "array":
                prop["items"] = {"type": param.items_type or "string"}
            if param.enum:
                prop["enum"] = param.enum
            properties[param.name] = prop
            if param.required:
                required.append(param.name)

        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            },
        }


@dataclass
class SkillResult:
    """Result from a skill execution."""
    status: SkillStatus
    data: Dict[str, Any] = field(default_factory=dict)
    message: str = ""
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.status == SkillStatus.SUCCESS

    @staticmethod
    def ok(data: Optional[Dict[str, Any]] = None, message: str = "") -> "SkillResult":
        return SkillResult(status=SkillStatus.SUCCESS, data=data or {}, message=message)

    @staticmethod
    def fail(message: str, errors: Optional[List[str]] = None) -> "SkillResult":
        return SkillResult(
            status=SkillStatus.FAILURE,
            message=message,
            errors=errors or [message],
        )

    @staticmethod
    def partial(data: Optional[Dict[str, Any]] = None, message: str = "", errors: Optional[List[str]] = None) -> "SkillResult":
        return SkillResult(
            status=SkillStatus.PARTIAL,
            data=data or {},
            message=message,
            errors=errors or [],
        )


class BaseSkill(ABC):
    """
    Base class for all skills.

    Skills are self-contained modules that expose tools (functions) for the
    orchestrator and agents to invoke. Each skill follows the Goose MCP extension
    pattern: register tools, execute them by name.
    """

    name: str = "base_skill"
    description: str = "Base skill interface"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self._tools: Dict[str, Tool] = {}
        self._register_tools()

    @abstractmethod
    def _register_tools(self) -> None:
        """Register all tools this skill exposes. Called during __init__."""
        pass

    def _add_tool(self, tool: Tool) -> None:
        """Register a single tool."""
        self._tools[tool.name] = tool

    def get_tools(self) -> List[Tool]:
        """Return all tools this skill exposes."""
        return list(self._tools.values())

    def get_tool(self, tool_name: str) -> Optional[Tool]:
        """Get a specific tool by name."""
        return self._tools.get(tool_name)

    def get_tool_names(self) -> List[str]:
        """Return names of all tools."""
        return list(self._tools.keys())

    def get_openai_tools(self) -> List[Dict[str, Any]]:
        """Return tools in OpenAI function calling format."""
        return [tool.to_openai_function() for tool in self._tools.values()]

    async def execute(self, tool_name: str, **kwargs) -> SkillResult:
        """Execute a specific tool from this skill."""
        tool = self._tools.get(tool_name)
        if not tool:
            return SkillResult.fail(f"Unknown tool: {tool_name}")

        if not tool.handler:
            return SkillResult.fail(f"Tool {tool_name} has no handler")

        try:
            return await tool.handler(**kwargs)
        except Exception as e:
            logger.error(f"Skill {self.name} tool {tool_name} failed: {e}", exc_info=True)
            return SkillResult.fail(f"Tool execution failed: {str(e)}")

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.name} tools={self.get_tool_names()}>"


class SkillRegistry:
    """
    Central registry for all skills.

    The orchestrator queries this to discover what tools are available
    and route tasks to appropriate skills.
    """

    def __init__(self):
        self._skills: Dict[str, BaseSkill] = {}
        self._tool_to_skill: Dict[str, str] = {}

    def register(self, skill: BaseSkill) -> None:
        """Register a skill and index its tools."""
        self._skills[skill.name] = skill
        for tool in skill.get_tools():
            self._tool_to_skill[tool.name] = skill.name

    def unregister(self, skill_name: str) -> None:
        """Unregister a skill."""
        skill = self._skills.pop(skill_name, None)
        if skill:
            for tool in skill.get_tools():
                self._tool_to_skill.pop(tool.name, None)

    def get_skill(self, name: str) -> Optional[BaseSkill]:
        """Get a skill by name."""
        return self._skills.get(name)

    def get_all_skills(self) -> List[BaseSkill]:
        """Get all registered skills."""
        return list(self._skills.values())

    def get_all_tools(self) -> List[Tool]:
        """Get all tools from all registered skills."""
        tools = []
        for skill in self._skills.values():
            tools.extend(skill.get_tools())
        return tools

    def get_all_openai_tools(self) -> List[Dict[str, Any]]:
        """Get all tools in OpenAI function calling format."""
        tools = []
        for skill in self._skills.values():
            tools.extend(skill.get_openai_tools())
        return tools

    def get_skill_for_tool(self, tool_name: str) -> Optional[BaseSkill]:
        """Find which skill owns a given tool."""
        skill_name = self._tool_to_skill.get(tool_name)
        if skill_name:
            return self._skills.get(skill_name)
        return None

    async def execute_tool(self, tool_name: str, **kwargs) -> SkillResult:
        """Execute a tool by name, routing to the appropriate skill."""
        skill = self.get_skill_for_tool(tool_name)
        if not skill:
            return SkillResult.fail(f"No skill found for tool: {tool_name}")
        return await skill.execute(tool_name, **kwargs)

    def __repr__(self) -> str:
        return f"<SkillRegistry skills={list(self._skills.keys())} tools={list(self._tool_to_skill.keys())}>"
