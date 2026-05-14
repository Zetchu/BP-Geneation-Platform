"""
LangGraph Supervisor Orchestrator — Skills-based BP Generation.

Refactored from fixed-pipeline to supervisor pattern. The supervisor is an
LLM-powered node that dynamically decides which skills to invoke based on
the current state, can spawn parallel workers via LangGraph Send API, and
manages feedback loops (review → revise).

Architecture:
    ┌──────────┐
    │Supervisor│ ← decides next step
    └─────┬────┘
          │
    ┌─────┼─────┐
    ▼     ▼     ▼
  Worker Worker Worker  (execute skills)
    │     │     │
    └─────┴─────┘
          │
    ┌─────▼────┐
    │Supervisor│ ← evaluates results, routes next
    └──────────┘
"""

from typing import Optional, Dict, Any, List, Callable, TypedDict, Literal
from datetime import datetime
from enum import Enum
import logging
import asyncio
import json

try:
    from langgraph.graph import StateGraph, END
    LANGGRAPH_AVAILABLE = True
except ImportError:
    LANGGRAPH_AVAILABLE = False
    StateGraph = None
    END = "END"

from app.agents.base import Document
from app.skills import get_skill_registry, SkillRegistry, SkillResult

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class WorkflowStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DATA_GATHERING = "data_gathering"
    METHODOLOGY_BUILDING = "methodology_building"
    AWAITING_APPROVAL = "awaiting_approval"
    EXCEL_BUILDING = "excel_building"
    CONTENT_GENERATION = "content_generation"
    REVIEWING = "reviewing"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SupervisorDecision(str, Enum):
    """What the supervisor decides to do next."""
    GATHER_DATA = "gather_data"
    BUILD_METHODOLOGY = "build_methodology"
    REVIEW_METHODOLOGY = "review_methodology"
    GENERATE_EXCEL = "generate_excel"
    REVIEW_EXCEL = "review_excel"
    GENERATE_CONTENT = "generate_content"
    AWAIT_APPROVAL = "await_approval"
    FINALIZE = "finalize"
    ERROR = "error"


class WorkflowState(TypedDict, total=False):
    """State for the LangGraph supervisor workflow."""
    # Identifiers
    business_plan_id: str
    entrepreneur_id: str
    session_id: str

    # Documents and data
    documents: List[Dict[str, Any]]
    extracted_data: Dict[str, Any]
    research_data: Dict[str, Any]
    intake_brief: Dict[str, Any]

    # Methodology
    methodology: Dict[str, Any]
    methodology_feedback: Dict[str, Any]
    methodology_approved: bool
    methodology_review_iteration: int

    # Excel
    excel_file_path: str
    excel_result: Dict[str, Any]
    excel_feedback: Dict[str, Any]
    excel_approved: bool
    excel_review_iteration: int

    # Content generation
    generated_sections: Dict[str, str]

    # Supervisor
    supervisor_decision: str
    supervisor_reason: str
    next_skills: List[str]
    data_request_count: int

    # Workflow tracking
    current_step: str
    step_history: List[str]
    workflow_status: str

    # Approval
    requires_approval: bool
    approval_message: str
    user_approved: bool
    user_feedback: str

    # Error handling
    error: str
    warnings: List[str]
    retry_count: int

    # Timestamps
    started_at: str
    completed_at: str

    # Configuration
    workflow_config: Dict[str, Any]


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

class LangGraphOrchestrator:
    """
    Supervisor-pattern orchestrator powered by LangGraph + Skills.

    The supervisor node evaluates the current state and decides which skill(s)
    to run next. Worker nodes execute the selected skills and update state.
    Conditional routing handles feedback loops and approval gates.
    """

    MAX_REVIEW_ITERATIONS = 3
    MAX_DATA_REQUESTS = 3

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.registry: SkillRegistry = get_skill_registry()

        # State storage
        self._states: Dict[str, WorkflowState] = {}
        self._callbacks: Dict[str, List[Callable]] = {}

        # Build the graph
        self.graph = self._build_graph() if LANGGRAPH_AVAILABLE else None

    # ------------------------------------------------------------------
    # Graph construction
    # ------------------------------------------------------------------

    def _build_graph(self):
        if not LANGGRAPH_AVAILABLE:
            logger.warning("LangGraph not available, using fallback orchestrator")
            return None

        workflow = StateGraph(WorkflowState)

        # Nodes
        workflow.add_node("supervisor", self._supervisor_node)
        workflow.add_node("data_gathering", self._data_gathering_node)
        workflow.add_node("methodology_building", self._methodology_building_node)
        workflow.add_node("methodology_review", self._methodology_review_node)
        workflow.add_node("excel_building", self._excel_building_node)
        workflow.add_node("excel_review", self._excel_review_node)
        workflow.add_node("content_generation", self._content_generation_node)
        workflow.add_node("await_approval", self._await_approval_node)
        workflow.add_node("finalize", self._finalize_node)

        # Entry point
        workflow.set_entry_point("supervisor")

        # Supervisor routes to the next node based on its decision
        workflow.add_conditional_edges(
            "supervisor",
            self._route_from_supervisor,
            {
                "gather_data": "data_gathering",
                "build_methodology": "methodology_building",
                "review_methodology": "methodology_review",
                "generate_excel": "excel_building",
                "review_excel": "excel_review",
                "generate_content": "content_generation",
                "await_approval": "await_approval",
                "finalize": "finalize",
                "error": END,
            },
        )

        # All worker nodes return to supervisor for next decision
        for node in ("data_gathering", "methodology_building", "methodology_review",
                      "excel_building", "excel_review", "content_generation"):
            workflow.add_edge(node, "supervisor")

        # Approval gate — always END to pause the graph.
        # User calls resume_after_methodology_approval() to continue.
        workflow.add_edge("await_approval", END)

        workflow.add_edge("finalize", END)

        return workflow.compile()

    # ------------------------------------------------------------------
    # Supervisor node — the brain
    # ------------------------------------------------------------------

    async def _supervisor_node(self, state: WorkflowState) -> WorkflowState:
        """
        LLM-powered supervisor that evaluates state and decides what to do next.

        Decision logic (deterministic for reliability, with option for LLM override):
        1. If no data gathered → GATHER_DATA
        2. If no methodology → BUILD_METHODOLOGY
        3. If methodology not reviewed → REVIEW_METHODOLOGY
        4. If methodology approved & approval required → AWAIT_APPROVAL
        5. If methodology approved & no excel → GENERATE_EXCEL
        6. If excel not reviewed → REVIEW_EXCEL
        7. If all done → FINALIZE
        """
        logger.info("Supervisor evaluating state...")

        step_history = state.get("step_history", [])
        decision = SupervisorDecision.ERROR
        reason = ""

        # Check for errors
        if state.get("error"):
            decision = SupervisorDecision.ERROR
            reason = f"Error detected: {state['error']}"

        # Phase 1: Data gathering
        elif not state.get("extracted_data") and not state.get("research_data"):
            decision = SupervisorDecision.GATHER_DATA
            reason = "No data gathered yet — starting data acquisition"

        # Phase 1b: Re-gather data ONLY when methodology review explicitly
        # rejected and the reviewer identified gaps to fill.  The
        # ``methodology_feedback`` dict is set by the review node; without it
        # we should never loop back to data gathering.
        elif (state.get("methodology_feedback") and
              state.get("methodology", {}).get("data_gaps") and
              state.get("data_request_count", 0) < self.MAX_DATA_REQUESTS and
              not state.get("methodology_approved")):
            gaps = state["methodology"]["data_gaps"]
            decision = SupervisorDecision.GATHER_DATA
            reason = f"Review rejected — filling data gaps: {gaps}"

        # Phase 2: Methodology
        elif not state.get("methodology"):
            decision = SupervisorDecision.BUILD_METHODOLOGY
            reason = "Data gathered, building financial methodology"

        # Phase 3: Methodology review
        elif not state.get("methodology_approved"):
            iteration = state.get("methodology_review_iteration", 0)
            if iteration >= self.MAX_REVIEW_ITERATIONS:
                # Force-approve after max iterations
                state["methodology_approved"] = True
                state["warnings"] = state.get("warnings", []) + [
                    "Methodology approved after max review iterations"
                ]
                decision = self._decide_post_methodology(state)
                reason = "Max methodology review iterations reached"
            elif state.get("methodology_feedback"):
                # Already reviewed, needs revision
                decision = SupervisorDecision.BUILD_METHODOLOGY
                reason = f"Methodology revision needed (iteration {iteration})"
            else:
                decision = SupervisorDecision.REVIEW_METHODOLOGY
                reason = "Methodology ready for review"

        # Phase 4: Post-methodology approval
        elif state.get("methodology_approved") and not state.get("user_approved") and not state.get("excel_result"):
            decision = self._decide_post_methodology(state)
            reason = "Methodology approved, deciding next step"

        # Phase 5: Excel generation
        elif state.get("methodology_approved") and not state.get("excel_result"):
            decision = SupervisorDecision.GENERATE_EXCEL
            reason = "Generating Excel financial model"

        # Phase 6: Excel review
        elif state.get("excel_result") and not state.get("excel_approved"):
            iteration = state.get("excel_review_iteration", 0)
            if iteration >= self.MAX_REVIEW_ITERATIONS:
                state["excel_approved"] = True
                state["warnings"] = state.get("warnings", []) + [
                    "Excel approved after max review iterations"
                ]
                # Continue to content generation, don't skip to finalize
                decision = SupervisorDecision.GENERATE_CONTENT
                reason = "Max Excel review iterations reached, proceeding to content generation"
            elif state.get("excel_feedback"):
                decision = SupervisorDecision.GENERATE_EXCEL
                reason = f"Excel revision needed (iteration {iteration})"
            else:
                decision = SupervisorDecision.REVIEW_EXCEL
                reason = "Excel ready for review"

        # Phase 7: Content generation (after excel is approved)
        elif state.get("excel_approved") and not state.get("generated_sections"):
            decision = SupervisorDecision.GENERATE_CONTENT
            reason = "Generating BP section content"

        # Phase 8: Finalize
        elif state.get("excel_approved") and state.get("generated_sections"):
            decision = SupervisorDecision.FINALIZE
            reason = "All phases complete — finalizing"

        else:
            decision = SupervisorDecision.FINALIZE
            reason = "Workflow complete"

        state["supervisor_decision"] = decision.value
        state["supervisor_reason"] = reason
        state["current_step"] = f"supervisor:{decision.value}"
        state["step_history"] = step_history + [f"supervisor:{decision.value}"]

        logger.info(f"Supervisor decision: {decision.value} — {reason}")

        return state

    def _decide_post_methodology(self, state: WorkflowState) -> SupervisorDecision:
        """Decide what to do after methodology is approved."""
        require_approval = state.get("workflow_config", {}).get("require_manual_approval", True)
        if require_approval and state.get("user_approved") is None:
            return SupervisorDecision.AWAIT_APPROVAL
        return SupervisorDecision.GENERATE_EXCEL

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    def _route_from_supervisor(self, state: WorkflowState) -> str:
        return state.get("supervisor_decision", "error")

    # ------------------------------------------------------------------
    # Worker nodes — each uses skills from the registry
    # ------------------------------------------------------------------

    async def _data_gathering_node(self, state: WorkflowState) -> WorkflowState:
        """Gather data using research and doc_extraction skills in parallel."""
        logger.info("Worker: data_gathering")
        state["workflow_status"] = WorkflowStatus.DATA_GATHERING.value

        tasks = []

        # Document extraction
        documents = state.get("documents", [])
        if documents:
            tasks.append(self._run_doc_extraction(documents))

        # Market research
        intake = state.get("intake_brief", {})
        industry = intake.get("industry") or "general"
        company = intake.get("company_name") or "the company"
        tasks.append(self._run_research(industry, company, intake))

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for r in results:
                if isinstance(r, Exception):
                    state.setdefault("warnings", []).append(str(r))
                    continue
                if isinstance(r, dict):
                    if "extracted_data" in r:
                        state["extracted_data"] = r["extracted_data"]
                    if "research_data" in r:
                        state["research_data"] = r["research_data"]

        state["data_request_count"] = state.get("data_request_count", 0) + 1
        return state

    async def _run_doc_extraction(self, documents: List[Dict[str, Any]]) -> Dict[str, Any]:
        doc_list = [{"file_path": d.get("file_path", ""), "filename": d.get("filename", "")} for d in documents]
        result = await self.registry.execute_tool("extract_from_documents", documents=doc_list)
        if result.success:
            return {"extracted_data": result.data}
        return {}

    async def _run_research(self, industry: str, company: str, context: Dict[str, Any]) -> Dict[str, Any]:
        result = await self.registry.execute_tool(
            "conduct_market_research",
            industry=industry,
            company_name=company,
            context=context,
        )
        if result.success or result.status.value == "partial":
            return {"research_data": result.data}
        return {}

    async def _methodology_building_node(self, state: WorkflowState) -> WorkflowState:
        """Build financial methodology using the methodology skill."""
        logger.info("Worker: methodology_building")
        state["workflow_status"] = WorkflowStatus.METHODOLOGY_BUILDING.value

        context = self._build_methodology_context(state)
        revision_feedback = state.get("methodology_feedback") if state.get("methodology_review_iteration", 0) > 0 else None

        result = await self.registry.execute_tool(
            "build_methodology",
            context=context,
            revision_feedback=revision_feedback,
        )

        if result.success:
            state["methodology"] = result.data
            # Clear review state for fresh review
            state["methodology_feedback"] = {}
        else:
            state["error"] = f"Methodology building failed: {result.message}"

        return state

    async def _methodology_review_node(self, state: WorkflowState) -> WorkflowState:
        """Review methodology using the review skill."""
        logger.info("Worker: methodology_review")
        state["workflow_status"] = WorkflowStatus.REVIEWING.value

        iteration = state.get("methodology_review_iteration", 0) + 1
        state["methodology_review_iteration"] = iteration

        result = await self.registry.execute_tool(
            "review_methodology",
            methodology=state.get("methodology", {}),
            extracted_data=state.get("extracted_data"),
            research_data=state.get("research_data"),
        )

        if result.success:
            review = result.data
            state["methodology_feedback"] = review
            state["methodology_approved"] = review.get("approved", False)
        else:
            # On review failure, auto-approve with warning
            state["methodology_approved"] = True
            state.setdefault("warnings", []).append(f"Methodology review failed: {result.message}")

        return state

    async def _excel_building_node(self, state: WorkflowState) -> WorkflowState:
        """Generate Excel model using the excel skill."""
        logger.info("Worker: excel_building")
        state["workflow_status"] = WorkflowStatus.EXCEL_BUILDING.value

        methodology = state.get("methodology", {})
        bp_id = state.get("business_plan_id", "unknown")
        intake = state.get("intake_brief", {})
        feedback = state.get("excel_feedback") if state.get("excel_review_iteration", 0) > 0 else None

        result = await self.registry.execute_tool(
            "generate_excel_model",
            methodology=methodology,
            bp_id=bp_id,
            company_name=intake.get("company_name", "Company"),
            industry=intake.get("industry", "General"),
            feedback=feedback,
        )

        if result.success or result.status.value == "partial":
            state["excel_result"] = result.data
            state["excel_file_path"] = result.data.get("file_path", "")
            state["excel_feedback"] = {}
            # If template fallback was used, auto-approve to avoid
            # review cycles that cannot improve a static template.
            if result.status.value == "partial":
                state["excel_approved"] = True
                state.setdefault("warnings", []).append(
                    "Excel generated using template fallback (auto-approved)"
                )
        else:
            state["error"] = f"Excel generation failed: {result.message}"

        return state

    async def _excel_review_node(self, state: WorkflowState) -> WorkflowState:
        """Review Excel output using the review skill."""
        logger.info("Worker: excel_review")
        state["workflow_status"] = WorkflowStatus.REVIEWING.value

        iteration = state.get("excel_review_iteration", 0) + 1
        state["excel_review_iteration"] = iteration

        result = await self.registry.execute_tool(
            "review_excel",
            generation_code=state.get("excel_result", {}),
            methodology=state.get("methodology", {}),
        )

        if result.success:
            review = result.data
            state["excel_feedback"] = review
            state["excel_approved"] = review.get("approved", False)
        else:
            state["excel_approved"] = True
            state.setdefault("warnings", []).append(f"Excel review failed: {result.message}")

        return state

    async def _content_generation_node(self, state: WorkflowState) -> WorkflowState:
        """Generate BP section content using the content_gen skill."""
        logger.info("Worker: content_generation")
        state["workflow_status"] = WorkflowStatus.CONTENT_GENERATION.value

        context = self._build_methodology_context(state)
        sections_to_generate = [
            "executive-summary", "problem-solution", "market-analysis",
            "business-model", "go-to-market", "team", "financials", "funding-request",
        ]

        generated: Dict[str, str] = {}
        for section_slug in sections_to_generate:
            result = await self.registry.execute_tool(
                "generate_section_content",
                section_slug=section_slug,
                context=context,
            )
            if result.success:
                generated[section_slug] = result.data.get("content", "")

        state["generated_sections"] = generated

        # Save generated content to Neo4j
        bp_id = state.get("business_plan_id")
        if bp_id and generated:
            for slug, content in generated.items():
                if content:
                    await self.registry.execute_tool(
                        "update_section",
                        bp_id=bp_id,
                        section_slug=slug,
                        content=content,
                    )

        return state

    async def _await_approval_node(self, state: WorkflowState) -> WorkflowState:
        """Pause for human approval."""
        logger.info("Worker: await_approval")
        state["current_step"] = "awaiting_approval"
        state["workflow_status"] = WorkflowStatus.AWAITING_APPROVAL.value
        state["requires_approval"] = True
        state["approval_message"] = "Methodology ready for review. Please approve to proceed."

        await self._notify_callbacks(state["business_plan_id"], "awaiting_approval", state)
        return state

    async def _finalize_node(self, state: WorkflowState) -> WorkflowState:
        """Finalize the workflow — save results, set status."""
        logger.info("Worker: finalize")
        state["current_step"] = "completed"
        state["completed_at"] = datetime.utcnow().isoformat()

        warnings = state.get("warnings", [])
        state["warnings"] = warnings

        if warnings:
            state["workflow_status"] = WorkflowStatus.COMPLETED_WITH_WARNINGS.value
        else:
            state["workflow_status"] = WorkflowStatus.COMPLETED.value

        # Save methodology to Neo4j
        await self._save_methodology_to_neo4j(state)

        await self._notify_callbacks(state["business_plan_id"], "completed", state)
        return state

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_methodology_context(self, state: WorkflowState) -> Dict[str, Any]:
        intake = state.get("intake_brief", {})
        context: Dict[str, Any] = {
            "industry": intake.get("industry", "general"),
            "business_model": intake.get("business_model", ""),
            "business_description": intake.get("business_description", ""),
            "funding_target": intake.get("funding_target"),
            "current_stage": intake.get("current_stage", "startup"),
            "company_name": intake.get("company_name", ""),
        }

        ed = state.get("extracted_data")
        if ed:
            context["company_name"] = ed.get("company_name") or context["company_name"]
            context["industry"] = ed.get("industry") or context["industry"]
            context["financial_data"] = ed.get("financial_data")
            context["market_data"] = ed.get("market_data")

        rd = state.get("research_data")
        if rd:
            context["market_size"] = rd.get("market_size")
            context["growth_rate"] = rd.get("growth_rate")
            context["competitors"] = rd.get("competitors")
            context["pricing_benchmarks"] = rd.get("pricing_benchmarks")

        return context

    async def _save_methodology_to_neo4j(self, state: WorkflowState) -> None:
        bp_id = state.get("business_plan_id")
        methodology = state.get("methodology", {})
        if not bp_id or not methodology:
            return

        try:
            metrics_md = "\n".join(f"- {m}" for m in methodology.get("key_metrics", []))
            content = f"""## Financial Methodology

**Approach:** {methodology.get('approach', 'N/A')}

**Template Type:** {methodology.get('template_type', 'N/A')}

**Key Metrics:**
{metrics_md}

**Rationale:**
{methodology.get('rationale', 'N/A')}
"""
            await self.registry.execute_tool(
                "update_section",
                bp_id=bp_id,
                section_slug="financials",
                content=content,
                title="Financial Methodology",
            )
        except Exception as e:
            logger.error(f"Failed to save methodology to Neo4j: {e}")

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    async def _notify_callbacks(self, bp_id: str, event: str, state: WorkflowState) -> None:
        callbacks = self._callbacks.get(bp_id, [])
        for callback in callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(event, state)
                else:
                    callback(event, state)
            except Exception as e:
                logger.error(f"Callback error: {e}")

    def register_callback(self, bp_id: str, callback: Callable) -> None:
        if bp_id not in self._callbacks:
            self._callbacks[bp_id] = []
        self._callbacks[bp_id].append(callback)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def start_generation(
        self,
        business_plan_id: str,
        entrepreneur_id: str,
        documents: Optional[List[Document]] = None,
        config: Optional[Dict[str, Any]] = None,
        intake_brief: Optional[Dict[str, Any]] = None,
    ) -> WorkflowState:
        """Start the BP generation workflow."""
        # Serialize documents for state
        doc_list = []
        if documents:
            doc_list = [
                {"id": d.id, "filename": d.filename, "file_path": d.file_path, "file_type": d.file_type}
                for d in documents
            ]

        state: WorkflowState = {
            "business_plan_id": business_plan_id,
            "entrepreneur_id": entrepreneur_id,
            "documents": doc_list,
            "intake_brief": intake_brief or {},
            "current_step": "start",
            "step_history": [],
            "workflow_status": WorkflowStatus.PENDING.value,
            "started_at": datetime.utcnow().isoformat(),
            "retry_count": 0,
            "data_request_count": 0,
            "methodology_review_iteration": 0,
            "excel_review_iteration": 0,
            "warnings": [],
            "generated_sections": {},
            "workflow_config": {
                "require_manual_approval": True,
                "max_review_iterations": self.MAX_REVIEW_ITERATIONS,
                **(config or {}),
            },
        }

        self._states[business_plan_id] = state

        if self.graph:
            return await self._run_langgraph_workflow(state)
        return await self._run_fallback_workflow(state)

    async def _run_langgraph_workflow(self, state: WorkflowState) -> WorkflowState:
        try:
            result = await self.graph.ainvoke(state)
            self._states[state["business_plan_id"]] = result
            return result
        except Exception as e:
            logger.error(f"LangGraph workflow error: {e}", exc_info=True)
            state["error"] = str(e)
            state["workflow_status"] = WorkflowStatus.FAILED.value
            return state

    async def _run_fallback_workflow(self, state: WorkflowState) -> WorkflowState:
        """Fallback sequential workflow when LangGraph is not available."""
        try:
            # Data gathering
            state = await self._data_gathering_node(state)
            if state.get("error"):
                return self._set_failed(state)

            # Methodology loop
            for _ in range(self.MAX_REVIEW_ITERATIONS):
                state = await self._methodology_building_node(state)
                if state.get("error"):
                    return self._set_failed(state)

                state = await self._methodology_review_node(state)
                if state.get("error"):
                    return self._set_failed(state)

                if state.get("methodology_approved"):
                    break
            else:
                state["methodology_approved"] = True
                state.setdefault("warnings", []).append("Methodology approved after max iterations")

            # Human approval
            if state.get("workflow_config", {}).get("require_manual_approval", True):
                state = await self._await_approval_node(state)
                return state  # Pauses here

            # Excel loop
            for _ in range(self.MAX_REVIEW_ITERATIONS):
                state = await self._excel_building_node(state)
                if state.get("error"):
                    return self._set_failed(state)

                state = await self._excel_review_node(state)
                if state.get("error"):
                    return self._set_failed(state)

                if state.get("excel_approved"):
                    break
            else:
                state["excel_approved"] = True
                state.setdefault("warnings", []).append("Excel approved after max iterations")

            # Content generation
            state = await self._content_generation_node(state)

            # Finalize
            state = await self._finalize_node(state)
            return state

        except Exception as e:
            logger.error(f"Fallback workflow error: {e}", exc_info=True)
            state["error"] = str(e)
            return self._set_failed(state)

    def _set_failed(self, state: WorkflowState) -> WorkflowState:
        state["workflow_status"] = WorkflowStatus.FAILED.value
        state["completed_at"] = datetime.utcnow().isoformat()
        return state

    async def resume_after_approval(
        self,
        business_plan_id: str,
        approved: bool,
        user_feedback: Optional[str] = None,
    ) -> WorkflowState:
        """Resume workflow after human approval."""
        state = self._states.get(business_plan_id)
        if not state:
            raise ValueError(f"No workflow state found for {business_plan_id}")

        if state.get("current_step") != "awaiting_approval":
            raise ValueError("Workflow not awaiting approval")

        state["user_approved"] = approved
        state["user_feedback"] = user_feedback or ""
        state["requires_approval"] = False

        if not approved:
            state["workflow_status"] = WorkflowStatus.CANCELLED.value
            state["completed_at"] = datetime.utcnow().isoformat()
            await self._notify_callbacks(business_plan_id, "cancelled", state)
            return state

        # Continue with Excel loop
        for _ in range(self.MAX_REVIEW_ITERATIONS):
            state = await self._excel_building_node(state)
            if state.get("error"):
                return self._set_failed(state)
            state = await self._excel_review_node(state)
            if state.get("error"):
                return self._set_failed(state)
            if state.get("excel_approved"):
                break
        else:
            state["excel_approved"] = True
            state.setdefault("warnings", []).append("Excel approved after max iterations")

        # Content generation
        state = await self._content_generation_node(state)

        # Finalize
        state = await self._finalize_node(state)
        return state

    # Kept for backwards compatibility with workflow.py
    async def resume_after_methodology_approval(
        self,
        business_plan_id: str,
        approved: bool,
        user_feedback: Optional[str] = None,
    ) -> WorkflowState:
        return await self.resume_after_approval(business_plan_id, approved, user_feedback)

    def get_workflow_state(self, business_plan_id: str) -> Optional[WorkflowState]:
        return self._states.get(business_plan_id)

    def get_methodology_for_approval(self, business_plan_id: str) -> Optional[Dict[str, Any]]:
        state = self._states.get(business_plan_id)
        if not state:
            return None
        methodology = state.get("methodology", {})
        return {
            "business_plan_id": business_plan_id,
            "approach": methodology.get("approach"),
            "template_type": methodology.get("template_type"),
            "assumptions": methodology.get("assumptions"),
            "key_metrics": methodology.get("key_metrics"),
            "rationale": methodology.get("rationale"),
            "data_gaps": methodology.get("data_gaps"),
            "confidence_score": methodology.get("confidence_score"),
            "review": state.get("methodology_feedback"),
            "warnings": state.get("warnings", []),
        }


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_orchestrator: Optional[LangGraphOrchestrator] = None


def create_orchestrator(config: Optional[Dict[str, Any]] = None) -> LangGraphOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = LangGraphOrchestrator(config)
    return _orchestrator


def get_orchestrator() -> LangGraphOrchestrator:
    return create_orchestrator()
