"""
Conversations API endpoints.

Handles chat conversation persistence per entrepreneur.
Users can view their old conversations and continue or start new ones.
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.guards import require_conversation_owner, require_entrepreneur_access
from app.services.conversation_service import conversation_service

router = APIRouter(prefix="/conversations", tags=["Conversations"])


# Request/Response Models
class ConversationCreate(BaseModel):
    title: Optional[str] = None
    business_plan_id: Optional[str] = None


class ConversationUpdate(BaseModel):
    title: str


class MessageCreate(BaseModel):
    role: str
    content: str
    tool_name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_calls: Optional[str] = None


# -------------------------------------------------------------------------
# Conversation Endpoints
# -------------------------------------------------------------------------

@router.get("/entrepreneur/{entrepreneur_id}", dependencies=[Depends(require_entrepreneur_access)])
async def list_conversations(entrepreneur_id: str, limit: int = 50, business_plan_id: Optional[str] = None):
    """Get conversations for an entrepreneur, optionally scoped to a BP."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    conversations = await conversation_service.get_entrepreneur_conversations(
        entrepreneur_id=entrepreneur_id,
        limit=limit,
        business_plan_id=business_plan_id,
    )
    return {"conversations": conversations}


@router.post("/entrepreneur/{entrepreneur_id}", dependencies=[Depends(require_entrepreneur_access)])
async def create_conversation(entrepreneur_id: str, data: ConversationCreate):
    """Create a new conversation for an entrepreneur."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    conversation = await conversation_service.create_conversation(
        entrepreneur_id=entrepreneur_id,
        title=data.title,
        business_plan_id=data.business_plan_id,
    )

    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create conversation. Make sure the entrepreneur exists.",
        )

    return {"conversation": conversation}


@router.get("/entrepreneur/{entrepreneur_id}/latest", dependencies=[Depends(require_entrepreneur_access)])
async def get_latest_conversation(entrepreneur_id: str, business_plan_id: Optional[str] = None):
    """Get the most recent conversation for an entrepreneur, optionally scoped to a BP."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    conversation = await conversation_service.get_latest_conversation(entrepreneur_id, business_plan_id=business_plan_id)

    if not conversation:
        return {"conversation": None}

    return {"conversation": conversation}


@router.get("/{conversation_id}", dependencies=[Depends(require_conversation_owner)])
async def get_conversation(conversation_id: str):
    """Get a conversation by ID with all messages."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    conversation = await conversation_service.get_conversation(conversation_id)

    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return {"conversation": conversation}


@router.get("/{conversation_id}/transcript", dependencies=[Depends(require_conversation_owner)])
async def get_transcript(conversation_id: str):
    """Get a readable conversation transcript."""
    if not conversation_service.is_available():
        raise HTTPException(status_code=503, detail="Neo4j not available")

    conversation = await conversation_service.get_conversation(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = conversation.get("messages", [])
    transcript = []
    for i, msg in enumerate(messages):
        transcript.append({
            "turn": i + 1,
            "role": msg.get("role", "unknown"),
            "content": msg.get("content", ""),
            "char_count": len(msg.get("content", "") or ""),
        })

    user_msgs = sum(1 for t in transcript if t["role"] == "user")
    assistant_msgs = sum(1 for t in transcript if t["role"] == "assistant")

    return {
        "conversation_id": conversation_id,
        "title": conversation.get("title"),
        "transcript": transcript,
        "stats": {
            "total_turns": len(transcript),
            "user_messages": user_msgs,
            "assistant_messages": assistant_msgs,
            "total_chars": sum(t["char_count"] for t in transcript),
        },
    }


@router.patch("/{conversation_id}", dependencies=[Depends(require_conversation_owner)])
async def update_conversation(conversation_id: str, data: ConversationUpdate):
    """Update a conversation's title."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    success = await conversation_service.update_conversation_title(
        conversation_id=conversation_id,
        title=data.title,
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return {"success": True}


@router.delete("/{conversation_id}", dependencies=[Depends(require_conversation_owner)])
async def delete_conversation(conversation_id: str):
    """Delete a conversation and all its messages."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    success = await conversation_service.delete_conversation(conversation_id)

    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return {"success": True}


# -------------------------------------------------------------------------
# Message Endpoints
# -------------------------------------------------------------------------

@router.get("/{conversation_id}/messages", dependencies=[Depends(require_conversation_owner)])
async def get_messages(
    conversation_id: str,
    limit: int = 100,
    offset: int = 0,
):
    """Get messages for a conversation."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    messages = await conversation_service.get_conversation_messages(
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
    )

    return {"messages": messages}


@router.post("/{conversation_id}/messages", dependencies=[Depends(require_conversation_owner)])
async def add_message(conversation_id: str, data: MessageCreate):
    """Add a message to a conversation."""
    if not conversation_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    message = await conversation_service.add_message(
        conversation_id=conversation_id,
        role=data.role,
        content=data.content,
        tool_name=data.tool_name,
        tool_call_id=data.tool_call_id,
        tool_calls=data.tool_calls,
    )

    if not message:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to add message. Make sure the conversation exists.",
        )

    return {"message": message}
