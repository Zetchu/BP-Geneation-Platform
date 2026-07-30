"""
Unit tests for the LLM provider factory (``app.core.llm_provider``).

These assert the two invariants that make the Kimi→GLM swap safe:

1. **Kimi stays byte-identical** — instant mode: temperature locked at 0.6,
   ``thinking`` disabled, native ``$web_search`` shim present, dynamic
   subagents OFF.
2. **GLM is correctly different** — free temperature, no ``thinking`` param, a
   plain ``ChatOpenAI`` (never ``KimiChatOpenAI``, whose ``$web_search``
   injection breaks z.ai), and dynamic subagents ON.

Run from the backend dir:  ``python -m pytest tests/test_llm_provider.py``
"""

import pytest

from app.core import llm_provider as p
from app.core.config import settings


@pytest.fixture
def kimi(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "kimi")
    monkeypatch.setattr(settings, "kimi_api_key", "test-kimi-key")
    monkeypatch.setattr(settings, "deep_agent_api_key", "")
    monkeypatch.setattr(settings, "use_kimi_native_search", True)
    monkeypatch.setattr(settings, "enable_dynamic_subagents", None)
    return settings


@pytest.fixture
def glm(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "glm")
    monkeypatch.setattr(settings, "glm_api_key", "test-glm-key")
    monkeypatch.setattr(settings, "enable_dynamic_subagents", None)
    return settings


# ── capability resolution ────────────────────────────────────────────────

def test_default_provider_is_kimi(kimi):
    caps = p.get_active_provider()
    assert caps.name == "kimi"
    assert caps.locked_temperature == 0.6
    assert caps.requires_thinking_disabled is True
    assert caps.supports_native_web_search is True
    assert caps.supports_dynamic_subagents is False


def test_glm_capabilities(glm):
    caps = p.get_active_provider()
    assert caps.name == "glm"
    assert caps.locked_temperature is None
    assert caps.requires_thinking_disabled is False
    assert caps.supports_native_web_search is False
    assert caps.supports_dynamic_subagents is True
    assert "z.ai" in caps.api_base


def test_dynamic_subagents_override(monkeypatch, kimi):
    # The explicit override wins over the provider default.
    monkeypatch.setattr(settings, "enable_dynamic_subagents", True)
    assert p.get_active_provider().supports_dynamic_subagents is True


# ── raw-completion params (httpx / AsyncOpenAI sites) ────────────────────

def test_chat_completion_params_kimi(kimi):
    params = p.chat_completion_params("agent")
    assert params["temperature"] == 0.6
    assert params["extra_body"] == {"thinking": {"type": "disabled"}}
    # Kimi locks the temperature even for the "analysis" purpose.
    assert p.chat_completion_params("analysis")["temperature"] == 0.6


def test_chat_completion_params_glm(glm):
    params = p.chat_completion_params("agent")
    assert "extra_body" not in params
    assert params["temperature"] == settings.glm_chat_temperature


# ── subagents / native search gating ─────────────────────────────────────

def test_subagents_config_kimi_disables_task(kimi):
    cfg = p.subagents_config()
    assert len(cfg) == 1 and cfg[0]["name"] == "general-purpose"


def test_subagents_config_glm_enables_task(glm):
    assert p.subagents_config() == []


def test_native_search_tools_kimi(kimi):
    tools = p.native_search_tools()
    assert len(tools) == 1 and tools[0].name == "$web_search"


def test_native_search_tools_glm(glm):
    assert p.native_search_tools() == []


# ── model construction ───────────────────────────────────────────────────

def test_build_chat_model_kimi_is_instant_mode(kimi):
    from app.deepagents.kimi_chat import KimiChatOpenAI

    model = p.build_chat_model("agent")
    assert isinstance(model, KimiChatOpenAI)
    assert model.temperature == 0.6
    assert model.extra_body == {"thinking": {"type": "disabled"}}
    assert model.enable_native_search is True


def test_build_chat_model_kimi_native_off(kimi):
    from app.deepagents.kimi_chat import KimiChatOpenAI

    model = p.build_chat_model("agent", enable_native_search=False)
    assert isinstance(model, KimiChatOpenAI)
    assert model.enable_native_search is False


def test_build_chat_model_glm_is_plain_chatopenai(glm):
    from langchain_openai import ChatOpenAI
    from app.deepagents.kimi_chat import KimiChatOpenAI

    model = p.build_chat_model("agent")
    # Must be a plain ChatOpenAI, NOT the Moonshot subclass.
    assert isinstance(model, ChatOpenAI)
    assert not isinstance(model, KimiChatOpenAI)
    assert getattr(model, "extra_body", None) in (None, {})
    assert model.temperature == settings.glm_chat_temperature


def test_build_chat_model_no_key_raises(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "kimi")
    monkeypatch.setattr(settings, "kimi_api_key", "")
    monkeypatch.setattr(settings, "deep_agent_api_key", "")
    with pytest.raises(ValueError):
        p.build_chat_model("agent")
