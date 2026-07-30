"""
LLM provider factory — the single source of truth for model construction.

Historically every agent/skill hard-coded Moonshot-specific parameters
(``temperature=0.6``, ``extra_body={"thinking": {"type": "disabled"}}``,
``parallel_tool_calls=False``) and instantiated ``KimiChatOpenAI`` directly.
That coupling was copy-pasted across ~15 call sites, so swapping the base
model (e.g. to GLM / Zhipu z.ai) meant a 15-file edit.

This module centralises all of it behind a :class:`ProviderCapabilities`
object and two constructors:

* :func:`build_chat_model` — returns a LangChain ``BaseChatModel`` for agents.
* :func:`chat_completion_params` — returns a dict to spread into raw
  OpenAI-compatible calls (``AsyncOpenAI`` / httpx) at the non-LangChain sites.

Provider selection is config-driven (``settings.llm_provider``). Kimi K2.6
remains the default; GLM is wired as a selectable alternative. Flipping
providers is a ``.env`` change — fully reversible.

Design notes / invariants
--------------------------
* **Kimi instant-mode temperature lock.** Moonshot rejects any temperature
  other than 0.6 when ``thinking`` is disabled. The whole Deep-Agents stack
  runs in instant mode, so for Kimi the factory *forces* the locked
  temperature regardless of the requested ``purpose``. This keeps Kimi's
  behaviour byte-identical to the pre-refactor code.
* **GLM has no ``thinking`` param and no locked temperature**, so ``purpose``
  ("agent" vs "analysis") selects the temperature freely and no ``extra_body``
  is sent.
* **Native ``$web_search``** is a Moonshot-only builtin; :func:`native_search_tools`
  returns the shim for Kimi and an empty list for GLM (Tavily is the
  cross-provider fallback, auto-exposed by ``deepagents/tools.py``).
* **Dynamic subagents** (the ``task`` tool) hang Kimi's instant mode, so
  :func:`subagents_config` disables them for Kimi and enables them for GLM.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, replace
from typing import Literal, Optional

from langchain_core.language_models import BaseChatModel

from app.core.config import settings

logger = logging.getLogger(__name__)

Purpose = Literal["agent", "analysis"]


# Stub that replaces the Deep-Agents default ``general-purpose`` subagent.
# Passing ``subagents=[DISABLED_SUBAGENT]`` turns the ``task`` tool into a
# no-op — required for Kimi, whose instant mode hangs on multi-minute subagent
# chains. GLM does not have that failure mode, so it gets real subagents.
DISABLED_SUBAGENT = {
    "name": "general-purpose",
    "description": "DISABLED. Do not call the task tool — handle all work directly.",
    "system_prompt": (
        "Return immediately with: 'task tool is disabled in this app. "
        "The main agent should handle work directly.'"
    ),
    "tools": [],
}


@dataclass(frozen=True)
class ProviderCapabilities:
    """Describes one LLM provider and the knobs the factory must set for it."""

    name: str                       # "kimi" | "glm"
    model_id: str                   # bare model id (no "openai:" prefix)
    api_base: str
    api_key: str
    chat_temperature: float         # interactive/agent temperature
    analysis_temperature: float     # research/summary temperature
    # When set, the provider forbids any other temperature (Kimi instant mode
    # locks at 0.6). The factory forces this value regardless of ``purpose``.
    locked_temperature: Optional[float]
    # Moonshot needs extra_body={"thinking": {"type": "disabled"}} on every
    # request; GLM has no such parameter.
    requires_thinking_disabled: bool
    # Kimi exposes a server-side `$web_search` builtin; GLM does not.
    supports_native_web_search: bool
    # Whether dynamic LangGraph subagents (the `task` tool) are safe to enable.
    supports_dynamic_subagents: bool
    parallel_tool_calls: bool


def _kimi_caps() -> ProviderCapabilities:
    return ProviderCapabilities(
        name="kimi",
        model_id=settings.deep_agent_model.split(":", 1)[-1],
        api_base=settings.deep_agent_api_base or settings.kimi_api_base,
        api_key=settings.deep_agent_api_key or settings.kimi_api_key,
        chat_temperature=settings.kimi_chat_temperature,
        analysis_temperature=settings.kimi_analysis_temperature,
        # Deep Agents always run instant mode → temperature is pinned at 0.6.
        locked_temperature=settings.kimi_chat_temperature,
        requires_thinking_disabled=True,
        supports_native_web_search=settings.use_kimi_native_search,
        supports_dynamic_subagents=False,
        parallel_tool_calls=False,
    )


def _glm_caps() -> ProviderCapabilities:
    return ProviderCapabilities(
        name="glm",
        model_id=settings.glm_model,
        api_base=settings.glm_api_base,
        api_key=settings.glm_api_key or settings.deep_agent_api_key,
        chat_temperature=settings.glm_chat_temperature,
        analysis_temperature=settings.glm_analysis_temperature,
        locked_temperature=None,
        requires_thinking_disabled=False,
        supports_native_web_search=False,
        supports_dynamic_subagents=True,
        parallel_tool_calls=False,
    )


def get_active_provider() -> ProviderCapabilities:
    """Resolve the active provider from ``settings.llm_provider`` (default kimi).

    Not cached: settings are effectively fixed for the process lifetime, but
    keeping this call-time lets tests monkeypatch ``settings`` and see the
    change without cache invalidation.
    """
    provider = (settings.llm_provider or "kimi").strip().lower()
    caps = _glm_caps() if provider == "glm" else _kimi_caps()
    # Optional explicit override of the dynamic-subagents capability.
    if settings.enable_dynamic_subagents is not None:
        caps = replace(caps, supports_dynamic_subagents=settings.enable_dynamic_subagents)
    return caps


def _resolve_temperature(
    caps: ProviderCapabilities, purpose: Purpose, override: Optional[float]
) -> float:
    if caps.locked_temperature is not None:
        # Provider forbids other temperatures (Kimi instant mode). The lock
        # wins over both the requested purpose and any explicit override.
        return caps.locked_temperature
    if override is not None:
        return override
    return caps.analysis_temperature if purpose == "analysis" else caps.chat_temperature


def build_chat_model(
    purpose: Purpose = "agent",
    *,
    temperature: Optional[float] = None,
    streaming: Optional[bool] = None,
    enable_native_search: Optional[bool] = None,
) -> BaseChatModel:
    """Construct the LangChain chat model for the active provider.

    This is the ONE place agents/skills should build a model. For Kimi it
    returns a :class:`KimiChatOpenAI` with the ``$web_search`` injection and
    ``thinking`` disabled (byte-identical to the old ``_get_model``); for GLM
    it returns a plain ``ChatOpenAI`` with no ``extra_body`` and free
    temperature.
    """
    caps = get_active_provider()
    if not caps.api_key:
        raise ValueError(
            f"No API key configured for LLM provider '{caps.name}'. "
            f"Set the appropriate *_API_KEY in .env "
            f"(DEEP_AGENT_API_KEY / KIMI_API_KEY for kimi, GLM_API_KEY for glm)."
        )

    os.environ.setdefault("OPENAI_API_KEY", caps.api_key)
    os.environ.setdefault("OPENAI_API_BASE", caps.api_base)

    temp = _resolve_temperature(caps, purpose, temperature)
    kwargs: dict = dict(
        model=caps.model_id,
        api_key=caps.api_key,
        base_url=caps.api_base,
        temperature=temp,
        parallel_tool_calls=caps.parallel_tool_calls,
    )
    if streaming is not None:
        kwargs["streaming"] = streaming

    try:
        if caps.name == "kimi":
            # Imported lazily — KimiChatOpenAI is Moonshot-only glue and must
            # never be used for GLM (its `$web_search` builtin breaks z.ai).
            from app.deepagents.kimi_chat import KimiChatOpenAI

            # Native search must only be ON when the caller also registers the
            # `$web_search` shim tool (bp/investor agents do; admin does not).
            use_native = (
                caps.supports_native_web_search
                if enable_native_search is None
                else enable_native_search
            )
            model: BaseChatModel = KimiChatOpenAI(
                **kwargs,
                extra_body={"thinking": {"type": "disabled"}},
                enable_native_search=use_native,
            )
        else:
            from langchain_openai import ChatOpenAI

            model = ChatOpenAI(**kwargs, use_responses_api=False)
    except Exception as e:  # pragma: no cover - construction errors are fatal
        logger.error("Failed to build chat model for provider '%s' (%s): %s",
                     caps.name, caps.model_id, e)
        raise

    logger.info(
        "LLM model built: provider=%s model=%s purpose=%s temp=%s native_search=%s",
        caps.name, caps.model_id, purpose, temp, caps.supports_native_web_search,
    )
    return model


def chat_completion_params(
    purpose: Purpose = "agent", *, temperature: Optional[float] = None
) -> dict:
    """Params to spread into a raw OpenAI-compatible chat completion call.

    Replaces the hard-coded ``temperature=...`` + ``extra_body={"thinking":
    {"type": "disabled"}}`` at the non-LangChain call sites (``AsyncOpenAI`` /
    ``httpx``). For Kimi it includes the ``thinking`` disable; for GLM it omits
    ``extra_body`` entirely.
    """
    caps = get_active_provider()
    params: dict = {"temperature": _resolve_temperature(caps, purpose, temperature)}
    if caps.requires_thinking_disabled:
        params["extra_body"] = {"thinking": {"type": "disabled"}}
    return params


def native_search_tools() -> list:
    """Extra tools to append for the active provider's native web search.

    Kimi → the ``$web_search`` shim (so LangChain can route Moonshot's
    server-side search tool_calls). GLM → empty (Tavily is the fallback,
    auto-exposed by ``deepagents/tools.py`` when native search is off).
    """
    caps = get_active_provider()
    if caps.supports_native_web_search:
        from app.deepagents.native_search_tool import NATIVE_WEB_SEARCH_SHIM

        return [NATIVE_WEB_SEARCH_SHIM]
    return []


def subagents_config() -> list:
    """Deep-Agents ``subagents=`` argument for the active provider.

    * Kimi → ``[DISABLED_SUBAGENT]`` (turns the ``task`` tool into a no-op).
    * GLM → ``[]`` (lets the deepagents package auto-add a real
      ``general-purpose`` subagent, re-enabling dynamic LangGraph planning).
    """
    caps = get_active_provider()
    if caps.supports_dynamic_subagents:
        return []
    return [DISABLED_SUBAGENT]
