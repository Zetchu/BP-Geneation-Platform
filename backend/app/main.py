"""
BP Agent Studio - Main FastAPI application.

A simplified platform for developing and testing the agentic BP generation workflow.
"""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.neo4j_db import init_neo4j, close_neo4j
from app.api.routes import admin, admin_agent, auth, copilot, entrepreneurs, health, workflow, conversations, websocket, debug, data_room, export, investors, investor_storage, tags
from app.agents.neo4j_agent import get_neo4j_agent, DataChange
from app.services.websocket_service import get_websocket_service

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    logger.info("Starting BP Agent Studio...")

    # ── Loud Kimi banner — make it impossible to silently regress on the model
    logger.info(
        f"KIMI MODEL: {settings.kimi_model} (deep_agent={settings.deep_agent_model}) "
        f"· chat_temp={settings.kimi_chat_temperature} · "
        f"analysis_temp={settings.kimi_analysis_temperature}"
    )

    # Loud auth-mode banner (plan risk #2)
    if settings.enable_service_auth:
        logger.warning(
            "AUTH MODE: service-auth ENABLED — X-API-Key + thin headers accepted "
            "alongside JWT. This is a dev/script convenience and MUST be off in "
            "production (set ENABLE_SERVICE_AUTH=false)."
        )
    else:
        logger.info("AUTH MODE: JWT only (service-auth disabled).")
    if settings.jwt_secret == "dev-only-CHANGE-ME-please":
        logger.warning(
            "JWT_SECRET is the default dev sentinel — set a strong secret in env "
            "before production deployment."
        )

    await init_neo4j()

    # Ensure the vector index for card embeddings (P6). Idempotent.
    try:
        from app.services.embedding_service import ensure_vector_index
        from app.services.embedding_subscriber import install_embedding_subscriber
        await ensure_vector_index()
        install_embedding_subscriber()
    except Exception as e:
        logger.warning(f"Could not ensure vector index (non-fatal): {e}")

    # Export jobs are in-memory tasks — any job still marked running in the
    # DB after a restart is an orphan; fail it so the UI stops waiting on it.
    try:
        from app.services.bp_export_service import fail_stale_running_jobs
        await fail_stale_running_jobs()
    except Exception as e:
        logger.warning(f"Stale export-job reconciliation failed (non-fatal): {e}")

    # Wire neo4j_agent events → WebSocket for live UI updates
    neo4j_agent = get_neo4j_agent()
    ws_service = get_websocket_service()

    async def _forward_to_websocket(change: DataChange) -> None:
        await ws_service.publish_data_change(
            entity_type=change.entity_type,
            entity_id=change.entity_id,
            change_type=change.change_type.value,
            data=change.data,
            business_plan_id=change.data.get("bp_id") if change.data else None,
        )

    neo4j_agent.register_event_handler(_forward_to_websocket)
    logger.info("Neo4j → WebSocket event bridge registered")

    yield
    # Shutdown
    logger.info("Shutting down BP Agent Studio...")
    await close_neo4j()


app = FastAPI(
    title=settings.app_name,
    description="BP Agent Studio - Agentic Business Plan Generation Platform",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS middleware
# `allow_origin_regex` covers tunnel hosts whose subdomain isn't known ahead
# of time (e.g. https://random-stuff-xyz.trycloudflare.com).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=(
        r"^https?://"
        r"(localhost|127\.0\.0\.1|benjbara\.ddns\.net|"
        r"[\w\-]+\.trycloudflare\.com|"
        r"[\w\-]+\.ngrok-free\.app|"
        r"[\w\-]+\.ngrok\.io|"
        r"[\w\-]+\.ts\.net)"
        r"(:\d+)?$"
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def api_key_guard(request: Request, call_next):
    """Edge guard for the legacy `STUDIO_API_KEY` mode.

    Active only when:
      - `STUDIO_API_KEY` is set, AND
      - `ENABLE_SERVICE_AUTH` is True (default in dev).

    When disabled, per-route `current_user` dependencies handle auth
    using JWT cookies (see `app.core.auth_dependencies`).

    Always allows unauthenticated access to:
      - /api/v1/auth/* — login / signup must reach the handler
      - CORS preflight (OPTIONS)
      - WebSocket upgrades (handled separately)
    """
    path = request.url.path
    method = request.method

    # Always-public paths
    if (
        method == "OPTIONS"
        or path.endswith("/websocket")
        or path.startswith(f"{settings.api_v1_prefix}/auth/")
    ):
        return await call_next(request)

    # Edge gate only when service auth is on AND a key is configured
    if (
        settings.enable_service_auth
        and settings.studio_api_key
        and path.startswith(settings.api_v1_prefix)
    ):
        supplied = request.headers.get("X-API-Key")
        # Accept JWT cookie as an alternative — its absence here means the
        # request is plain anonymous, which `current_user` will 401 if it
        # hits a protected route.
        has_jwt = bool(request.cookies.get(settings.jwt_cookie_name))
        if supplied != settings.studio_api_key and not has_jwt:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing or invalid API key (or JWT cookie)"},
            )
    return await call_next(request)

# Include routers
app.include_router(health.router)
app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(admin.router, prefix=settings.api_v1_prefix)
app.include_router(admin_agent.router, prefix=settings.api_v1_prefix)
app.include_router(copilot.router, prefix=settings.api_v1_prefix)
app.include_router(entrepreneurs.router, prefix=settings.api_v1_prefix)
app.include_router(workflow.router, prefix=settings.api_v1_prefix)
app.include_router(conversations.router, prefix=settings.api_v1_prefix)
app.include_router(websocket.router, prefix=settings.api_v1_prefix)
app.include_router(debug.router, prefix=settings.api_v1_prefix)
app.include_router(data_room.router, prefix=settings.api_v1_prefix)
app.include_router(export.router, prefix=settings.api_v1_prefix)
app.include_router(investors.router, prefix=settings.api_v1_prefix)
app.include_router(investors.visibility_router, prefix=settings.api_v1_prefix)
app.include_router(investors.follow_router, prefix=settings.api_v1_prefix)
app.include_router(investors.templates_router, prefix=settings.api_v1_prefix)
app.include_router(investor_storage.router, prefix=settings.api_v1_prefix)
app.include_router(tags.router, prefix=settings.api_v1_prefix)
app.include_router(tags.embeddings_router, prefix=settings.api_v1_prefix)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "BP Agent Studio API",
        "version": "1.0.0",
        "docs": "/docs",
    }
