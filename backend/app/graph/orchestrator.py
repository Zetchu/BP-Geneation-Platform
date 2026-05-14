"""
BP Generation Orchestrator — Delegates to LangGraph Supervisor Orchestrator.

This module preserves the public API (get_orchestrator, WorkflowStatus) and
delegates all workflow execution to the LangGraph supervisor orchestrator
which uses the skills layer.

The BPGenerationOrchestrator class is a thin wrapper around the
LangGraphOrchestrator for backwards compatibility.
"""

from typing import Optional, Dict, Any, List, Callable
import logging

from app.agents.base import AgentState, Document
from app.graph.langgraph_orchestrator import (
    LangGraphOrchestrator,
    WorkflowStatus,
    create_orchestrator as _create_lg_orchestrator,
    get_orchestrator as _get_lg_orchestrator,
)

logger = logging.getLogger(__name__)

# Re-export WorkflowStatus for backwards compatibility
__all__ = ["BPGenerationOrchestrator", "WorkflowStatus", "create_orchestrator", "get_orchestrator"]


class BPGenerationOrchestrator:
    """
    Thin wrapper around LangGraphOrchestrator for backwards compatibility.

    All actual orchestration is handled by the LangGraph supervisor.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self._lg = _create_lg_orchestrator(config)

    async def start_generation(
        self,
        business_plan_id: str,
        entrepreneur_id: str,
        documents: Optional[List[Document]] = None,
        config: Optional[Dict[str, Any]] = None,
        intake_brief: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return await self._lg.start_generation(
            business_plan_id=business_plan_id,
            entrepreneur_id=entrepreneur_id,
            documents=documents,
            config=config,
            intake_brief=intake_brief,
        )

    async def resume_after_methodology_approval(
        self,
        business_plan_id: str,
        approved: bool,
        user_feedback: Optional[str] = None,
    ) -> Dict[str, Any]:
        return await self._lg.resume_after_methodology_approval(
            business_plan_id=business_plan_id,
            approved=approved,
            user_feedback=user_feedback,
        )

    def register_callback(self, bp_id: str, callback: Callable) -> None:
        self._lg.register_callback(bp_id, callback)

    def get_workflow_state(self, business_plan_id: str) -> Optional[Dict[str, Any]]:
        return self._lg.get_workflow_state(business_plan_id)

    def get_methodology_for_approval(self, business_plan_id: str) -> Optional[Dict[str, Any]]:
        return self._lg.get_methodology_for_approval(business_plan_id)


# Singleton
_orchestrator: Optional[BPGenerationOrchestrator] = None


def create_orchestrator(config: Optional[Dict[str, Any]] = None) -> BPGenerationOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = BPGenerationOrchestrator(config)
    return _orchestrator


def get_orchestrator() -> BPGenerationOrchestrator:
    return create_orchestrator()
