"""
Configuration settings for BP Agent Studio.

Simplified config focused on Neo4j and AI services.
"""

from pydantic_settings import BaseSettings
from typing import List, Optional, Union
from functools import lru_cache
import json


class Settings(BaseSettings):
    # Application
    app_name: str = "BP Agent Studio"
    app_env: str = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # CORS - accepts both list and JSON string
    # Includes localhost variants + the DDNS hostname + common tunnel suffixes.
    # When the frontend is served from one of these origins, browser fetches
    # to /api/* (proxied through Vite) are allowed.
    cors_origins: Union[List[str], str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:5176",
        "http://127.0.0.1:5174",
        # Direct DDNS exposure
        "http://benjbara.ddns.net:5174",
        "http://benjbara.ddns.net",
        "https://benjbara.ddns.net",
        # Tunnel patterns — exact subdomains are unknown ahead of time, so we
        # also flip on a regex matcher in main.py via allow_origin_regex.
    ]

    @property
    def cors_origins_list(self) -> List[str]:
        if isinstance(self.cors_origins, str):
            try:
                return json.loads(self.cors_origins)
            except json.JSONDecodeError:
                return [self.cors_origins]
        return self.cors_origins

    # AI Configuration — Kimi K2.6 (Moonshot AI)
    # Verified 2026-04-27: model id `kimi-k2.6` exists on api.moonshot.ai/v1.
    # Same dual-mode contract as K2.5:
    #   • instant (thinking disabled, temp=0.6) — interactive chat, tool calls
    #   • thinking (thinking enabled, temp=1.0) — complex analysis; returns
    #     `reasoning_content` separately from `content`
    # Native builtin tool `$web_search` is exposed by both modes.
    kimi_api_key: str = ""
    kimi_api_base: str = "https://api.moonshot.ai/v1"
    kimi_model: str = "kimi-k2.6"
    kimi_model_context_window: int = 131072  # 128K tokens usable (256K advertised, conservative)
    kimi_max_output_tokens: int = 8192
    kimi_chat_temperature: float = 0.6       # instant mode for interactive chat (REQUIRED when thinking disabled)
    kimi_analysis_temperature: float = 1.0   # thinking mode for research/review (REQUIRED when thinking enabled)

    # Deep Agent Configuration
    # NOTE: LangChain's `bind_tools` rejects `type: "builtin_function"` because
    # it isn't in `_WellKnownOpenAITools`. We work around this with a custom
    # `KimiChatOpenAI` subclass that injects Kimi's native `$web_search` into
    # the request payload AFTER LangChain has finished tool conversion. See
    # `app/deepagents/kimi_chat.py`. The agent gets a thin shim tool named
    # `$web_search` that echoes its arguments back so the Moonshot server can
    # then perform the actual search and return snippets in the next turn.
    # → Deep Agents stay in instant mode (thinking=disabled, temp=0.6).
    # → Tavily wrapper kept as a side-by-side fallback for cost/quality A/B.
    deep_agent_model: str = "openai:kimi-k2.6"  # provider:model format for Deep Agents
    deep_agent_api_base: str = "https://api.moonshot.ai/v1"
    deep_agent_api_key: str = ""  # falls back to kimi_api_key if empty

    # Toggle Kimi's native `$web_search` builtin (server-side at Moonshot,
    # ~$0.005/call). When enabled, the agent gets a `$web_search` shim tool
    # in addition to the Tavily-backed `search_web`. The agent prompt steers
    # it toward `$web_search` first; Tavily remains as a graceful fallback
    # if the shim returns empty or the budget runs out.
    use_kimi_native_search: bool = True

    # ── LLM provider selection ─────────────────────────────────────────────
    # `kimi` (default) keeps the byte-identical Moonshot instant-mode path.
    # `glm` routes all model construction to Zhipu / z.ai (OpenAI-compatible)
    # via the provider factory in `app/core/llm_provider.py`. GLM has no
    # `thinking` param, no locked temperature, no native `$web_search`
    # (Tavily is the fallback), and DOES support dynamic LangGraph subagents.
    # Switching is a `.env` change — nothing else needs to move.
    llm_provider: str = "kimi"  # "kimi" | "glm"

    # GLM (Zhipu / z.ai) — only used when llm_provider="glm".
    glm_api_key: str = ""
    glm_api_base: str = "https://api.z.ai/api/paas/v4"
    # Set GLM_MODEL to the confirmed z.ai model id (e.g. the GLM 5.2 slug)
    # once it has been validated end-to-end. `glm-4.6` is a safe placeholder.
    glm_model: str = "glm-4.6"
    glm_chat_temperature: float = 0.7
    glm_analysis_temperature: float = 0.7

    # Explicit override for the dynamic-subagents capability. None = use the
    # provider default (kimi off / glm on). Set true/false to force it.
    enable_dynamic_subagents: Optional[bool] = None

    # External search tools (P2)
    # When empty, the corresponding agent tool returns an explicit "not
    # configured" error so the agent surfaces the gap to the user instead
    # of fabricating results.
    tavily_api_key: str = ""
    google_places_api_key: str = ""

    # Per-actor daily search budgets — protect API spend.
    # Reset at UTC midnight via the natural date key in the budget service.
    daily_web_search_budget: int = 50
    daily_maps_search_budget: int = 25

    # Neo4j Graph Database
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "password"
    neo4j_database: str = "neo4j"

    # Access control — if set, requests must carry `X-API-Key` matching this value.
    # Leave empty in development to disable auth.
    studio_api_key: str = ""

    # JWT auth (P1 — real user auth)
    # `jwt_secret` MUST be set in production via env (a long random string).
    # The default is a dev-only sentinel that loudly logs a warning at startup.
    jwt_secret: str = "dev-only-CHANGE-ME-please"
    jwt_algorithm: str = "HS256"
    jwt_expiry_seconds: int = 3600  # 1h sliding window
    jwt_cookie_name: str = "bpas_jwt"
    # `Secure` cookies require HTTPS — flip on in production via env.
    jwt_cookie_secure: bool = False
    # `SameSite=Lax` for same-origin SPA + Vite proxy / Cloudflare tunnel.
    jwt_cookie_samesite: str = "lax"

    # Service auth coexists with JWT for dev/scripts. When False, only JWT is
    # accepted on protected routes — required for production-like deployments.
    enable_service_auth: bool = True

    # BP Export — canonical Excel template path (read-only reference used as the
    # first-generation starting point; subsequent generations start from the
    # most recent approved sandbox stored in the Data Room).
    bp_excel_template_path: str = "app/skills/bp_templates/bp_template_generator_v4_1.py"

    # BP Export — sandbox root. Each BP gets a subdirectory here for iterative
    # Excel generation. Sandboxes are ephemeral; approved versions are snapshotted
    # to the Data Room `/Exports/{timestamp}/` folder.
    bp_sandbox_root: str = "./bp-sandbox"

    class Config:
        env_file = ".env"
        case_sensitive = False


@lru_cache()
def get_settings() -> Settings:
    return Settings()


# Clear lru_cache to ensure fresh settings
get_settings.cache_clear()
settings = get_settings()
