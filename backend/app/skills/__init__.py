"""
Skills Layer - Goose-style reusable capability modules.

All skills are registered in a central SkillRegistry that the orchestrator
queries to discover available tools.
"""

from app.skills.base import BaseSkill, SkillResult, SkillStatus, Tool, ToolParameter, SkillRegistry
from app.skills.neo4j_skill import Neo4jSkill
from app.skills.research_skill import ResearchSkill
from app.skills.doc_extraction_skill import DocExtractionSkill
from app.skills.methodology_skill import MethodologySkill
from app.skills.review_skill import ReviewSkill
from app.skills.excel_skill import ExcelSkill
from app.skills.content_gen_skill import ContentGenSkill
from app.skills.kimi_builtin_skill import KimiBuiltinSkill

__all__ = [
    # Base
    "BaseSkill",
    "SkillResult",
    "SkillStatus",
    "Tool",
    "ToolParameter",
    "SkillRegistry",
    # Skills
    "Neo4jSkill",
    "ResearchSkill",
    "DocExtractionSkill",
    "MethodologySkill",
    "ReviewSkill",
    "ExcelSkill",
    "ContentGenSkill",
    "KimiBuiltinSkill",
    # Factory
    "create_skill_registry",
    "get_skill_registry",
]


# Singleton registry
_registry = None


def create_skill_registry() -> SkillRegistry:
    """Create a SkillRegistry with all skills registered."""
    global _registry
    if _registry is not None:
        return _registry

    registry = SkillRegistry()
    registry.register(Neo4jSkill())
    registry.register(ResearchSkill())
    registry.register(DocExtractionSkill())
    registry.register(MethodologySkill())
    registry.register(ReviewSkill())
    registry.register(ExcelSkill())
    registry.register(ContentGenSkill())
    registry.register(KimiBuiltinSkill())

    _registry = registry
    return registry


def get_skill_registry() -> SkillRegistry:
    """Get or create the singleton SkillRegistry."""
    return create_skill_registry()
