"""
Workflow API Routes - Endpoints for BP generation workflow.

Provides endpoints for:
- Starting BP generation
- Checking generation status
- Approving methodology
- Getting methodology for approval
"""

from typing import Optional, List
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
import logging

from app.graph.orchestrator import get_orchestrator, WorkflowStatus
from app.agents.base import Document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workflow", tags=["Workflow"])


# Request/Response Models

class DocumentInput(BaseModel):
    """Input for a document."""
    id: str
    filename: str
    file_path: str
    file_type: str


class IntakeBriefInput(BaseModel):
    """Input from intake conversation."""
    business_description: Optional[str] = None
    industry: Optional[str] = None
    business_model: Optional[str] = None
    bp_purpose: Optional[str] = None
    funding_target: Optional[str] = None
    current_stage: Optional[str] = None
    target_customer: Optional[str] = None
    confidence_scores: Optional[dict] = None


class StartGenerationRequest(BaseModel):
    """Request to start BP generation."""
    documents: Optional[List[DocumentInput]] = None
    intake_brief: Optional[IntakeBriefInput] = None
    require_manual_approval: bool = True
    max_review_iterations: int = 3


class ApproveMethodologyRequest(BaseModel):
    """Request to approve methodology."""
    approved: bool
    feedback: Optional[str] = None


class WorkflowStatusResponse(BaseModel):
    """Response with workflow status."""
    business_plan_id: str
    entrepreneur_id: Optional[str] = None
    status: str
    current_step: Optional[str] = None
    step_history: List[str] = []
    requires_approval: bool = False
    approval_message: Optional[str] = None
    error: Optional[str] = None
    warnings: List[str] = []
    excel_file_path: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class MethodologyForApprovalResponse(BaseModel):
    """Response with methodology details for approval."""
    business_plan_id: str
    approach: Optional[str] = None
    template_type: Optional[str] = None
    assumptions: Optional[dict] = None
    key_metrics: Optional[List[str]] = None
    rationale: Optional[str] = None
    data_gaps: Optional[List[str]] = None
    confidence_score: Optional[float] = None
    review: Optional[dict] = None
    warnings: List[str] = []


# Endpoints

@router.post(
    "/{entrepreneur_id}/business-plans/{bp_id}/start-generation",
    response_model=WorkflowStatusResponse,
    summary="Start BP Generation",
    description="Start the BP generation workflow with optional documents and intake data."
)
async def start_generation(
    entrepreneur_id: str,
    bp_id: str,
    request: StartGenerationRequest,
    background_tasks: BackgroundTasks
):
    """Start the BP generation workflow."""
    orchestrator = get_orchestrator()

    # Convert documents
    documents = None
    if request.documents:
        documents = [
            Document(
                id=doc.id,
                filename=doc.filename,
                file_path=doc.file_path,
                file_type=doc.file_type
            )
            for doc in request.documents
        ]

    # Convert intake brief
    intake_brief = None
    if request.intake_brief:
        intake_brief = request.intake_brief.model_dump(exclude_none=True)

    # Configuration
    config = {
        "require_manual_approval": request.require_manual_approval,
        "max_review_iterations": request.max_review_iterations
    }

    try:
        # Start workflow (runs in background for long operations)
        state = await orchestrator.start_generation(
            business_plan_id=bp_id,
            entrepreneur_id=entrepreneur_id,
            documents=documents,
            config=config,
            intake_brief=intake_brief
        )

        return _state_to_response(state)

    except Exception as e:
        logger.error(f"Failed to start generation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/{entrepreneur_id}/business-plans/{bp_id}/generation-status",
    response_model=WorkflowStatusResponse,
    summary="Get Generation Status",
    description="Get the current status of the BP generation workflow."
)
async def get_generation_status(entrepreneur_id: str, bp_id: str):
    """Get the current workflow status."""
    orchestrator = get_orchestrator()
    state = orchestrator.get_workflow_state(bp_id)

    if not state:
        raise HTTPException(status_code=404, detail="No workflow found for this business plan")

    return _state_to_response(state)


@router.get(
    "/{entrepreneur_id}/business-plans/{bp_id}/methodology-for-approval",
    response_model=MethodologyForApprovalResponse,
    summary="Get Methodology for Approval",
    description="Get methodology details for human review and approval."
)
async def get_methodology_for_approval(entrepreneur_id: str, bp_id: str):
    """Get methodology details for approval UI."""
    orchestrator = get_orchestrator()
    methodology = orchestrator.get_methodology_for_approval(bp_id)

    if not methodology:
        raise HTTPException(status_code=404, detail="No methodology found for approval")

    return MethodologyForApprovalResponse(
        business_plan_id=methodology["business_plan_id"],
        approach=methodology.get("approach"),
        template_type=methodology.get("template_type"),
        assumptions=methodology.get("assumptions"),
        key_metrics=methodology.get("key_metrics"),
        rationale=methodology.get("rationale"),
        data_gaps=methodology.get("data_gaps"),
        confidence_score=methodology.get("confidence_score"),
        review=methodology.get("review"),
        warnings=methodology.get("warnings", [])
    )


@router.post(
    "/{entrepreneur_id}/business-plans/{bp_id}/approve-methodology",
    response_model=WorkflowStatusResponse,
    summary="Approve Methodology",
    description="Approve or reject the methodology to continue or cancel the workflow."
)
async def approve_methodology(
    entrepreneur_id: str,
    bp_id: str,
    request: ApproveMethodologyRequest
):
    """Approve or reject methodology to continue workflow."""
    orchestrator = get_orchestrator()

    try:
        state = await orchestrator.resume_after_methodology_approval(
            business_plan_id=bp_id,
            approved=request.approved,
            user_feedback=request.feedback
        )

        return _state_to_response(state)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to approve methodology: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _state_to_response(state: dict) -> WorkflowStatusResponse:
    """Convert AgentState to response model."""
    # Determine status
    current_step = state.get("current_step", "unknown")
    if current_step == "completed":
        status = state.get("workflow_status", WorkflowStatus.COMPLETED.value)
    elif current_step == "error":
        status = WorkflowStatus.FAILED.value
    elif current_step == "cancelled":
        status = WorkflowStatus.CANCELLED.value
    elif state.get("requires_approval"):
        status = WorkflowStatus.AWAITING_APPROVAL.value
    else:
        status = WorkflowStatus.RUNNING.value

    # Collect warnings
    warnings = []
    warnings.extend(state.get("methodology_warnings", []))
    warnings.extend(state.get("excel_warnings", []))
    warnings.extend(state.get("completion_warnings", []))

    return WorkflowStatusResponse(
        business_plan_id=state.get("business_plan_id", ""),
        entrepreneur_id=state.get("entrepreneur_id"),
        status=status,
        current_step=current_step,
        step_history=state.get("step_history", []),
        requires_approval=state.get("requires_approval", False),
        approval_message=state.get("approval_message"),
        error=state.get("error"),
        warnings=warnings,
        excel_file_path=state.get("excel_file_path"),
        started_at=state.get("started_at") if isinstance(state.get("started_at"), str) else (state["started_at"].isoformat() if state.get("started_at") else None),
        completed_at=state.get("completed_at") if isinstance(state.get("completed_at"), str) else (state["completed_at"].isoformat() if state.get("completed_at") else None)
    )
