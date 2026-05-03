"""
Health check endpoint.
"""

from fastapi import APIRouter
from app.core.neo4j_db import neo4j_conn

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """Health check endpoint."""
    neo4j_status = "connected" if neo4j_conn.is_connected() else "disconnected"

    return {
        "status": "healthy",
        "neo4j": neo4j_status,
    }
