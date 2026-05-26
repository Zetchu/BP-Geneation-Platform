"""
Neo4j Skill - Database read/write operations for business plans.

Extracted from neo4j_agent.py. Provides tools for reading and writing
BP structure, sections, cards, and session data.
"""

from typing import Any, Dict, List, Optional
import logging

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.agents.neo4j_agent import get_neo4j_agent

logger = logging.getLogger(__name__)


class Neo4jSkill(BaseSkill):
    """Skill for Neo4j database operations on business plans."""

    name = "neo4j"
    description = "Read and write business plan data in Neo4j graph database"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="read_bp_structure",
            description="Read the full structure of a business plan including all tabs and cards",
            parameters=[
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
            ],
            handler=self._read_bp_structure,
        ))

        self._add_tool(Tool(
            name="update_section",
            description="Update or create content in a specific business plan section/tab",
            parameters=[
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
                ToolParameter(
                    name="section_slug", type="string",
                    description="Section identifier",
                    enum=[
                        "executive-summary", "problem-solution", "market-analysis",
                        "business-model", "go-to-market", "team", "financials",
                        "funding-request",
                    ],
                ),
                ToolParameter(name="content", type="string", description="Markdown content for the section"),
                ToolParameter(name="title", type="string", description="Card title", required=False),
            ],
            handler=self._update_section,
        ))

        self._add_tool(Tool(
            name="add_card",
            description="Add a new card to a tab in the business plan",
            parameters=[
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
                ToolParameter(name="tab_slug", type="string", description="Tab slug to add the card to"),
                ToolParameter(name="title", type="string", description="Card title"),
                ToolParameter(name="content", type="string", description="Markdown content"),
            ],
            handler=self._add_card,
        ))

        self._add_tool(Tool(
            name="delete_card",
            description="Delete a card from the business plan",
            parameters=[
                ToolParameter(name="card_id", type="string", description="Card ID to delete"),
            ],
            handler=self._delete_card,
        ))

        self._add_tool(Tool(
            name="save_session_data",
            description="Save workflow/session data to Neo4j for persistence",
            parameters=[
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
                ToolParameter(name="data_type", type="string", description="Type of data being saved"),
                ToolParameter(name="data", type="object", description="Data to save as JSON"),
            ],
            handler=self._save_session_data,
        ))

        self._add_tool(Tool(
            name="get_session_data",
            description="Retrieve saved session data for a business plan",
            parameters=[
                ToolParameter(name="bp_id", type="string", description="Business plan ID"),
                ToolParameter(name="data_type", type="string", description="Type of data to retrieve", required=False),
            ],
            handler=self._get_session_data,
        ))

    async def _read_bp_structure(self, bp_id: str) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        structure = await agent.get_bp_structure(bp_id)
        if not structure:
            return SkillResult.fail(f"Business plan {bp_id} not found")

        return SkillResult.ok(data=structure, message="BP structure retrieved")

    async def _update_section(
        self,
        bp_id: str,
        section_slug: str,
        content: str,
        title: Optional[str] = None,
    ) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        result = await agent.update_bp_section(
            bp_id=bp_id,
            section_slug=section_slug,
            content=content,
            agent_name="neo4j_skill",
            title=title,
        )

        if result.success:
            return SkillResult.ok(data=result.data, message=result.message)
        return SkillResult.fail(result.message)

    async def _add_card(
        self,
        bp_id: str,
        tab_slug: str,
        title: str,
        content: str,
    ) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        result = await agent.add_card_to_tab(
            bp_id=bp_id,
            tab_slug=tab_slug,
            title=title,
            content=content,
            agent_name="neo4j_skill",
        )

        if result.success:
            return SkillResult.ok(data=result.data, message=result.message)
        return SkillResult.fail(result.message)

    async def _delete_card(self, card_id: str) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        result = await agent.delete_card(card_id=card_id, agent_name="neo4j_skill")
        if result.success:
            return SkillResult.ok(message=result.message)
        return SkillResult.fail(result.message)

    async def _save_session_data(
        self,
        bp_id: str,
        data_type: str,
        data: Dict[str, Any],
    ) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        result = await agent.save_session_data(
            bp_id=bp_id,
            data_type=data_type,
            data=data,
            agent_name="neo4j_skill",
        )

        if result.success:
            return SkillResult.ok(data={"id": result.entity_id}, message=result.message)
        return SkillResult.fail(result.message)

    async def _get_session_data(
        self,
        bp_id: str,
        data_type: Optional[str] = None,
    ) -> SkillResult:
        agent = get_neo4j_agent()
        if not agent.is_available():
            return SkillResult.fail("Neo4j database not available")

        data = await agent.get_session_data(bp_id=bp_id, data_type=data_type)
        return SkillResult.ok(data={"items": data}, message=f"Retrieved {len(data)} items")
