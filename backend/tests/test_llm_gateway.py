"""Unit tests for the LangChain LLM gateway message translation.

Ensures the infrastructure gateway correctly converts between domain
:class:`LLMMessage` objects and LangChain message objects in both directions,
which is the boundary that keeps LangChain out of the domain.
"""
import json

import httpx
import pytest
from langchain.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.core.config import Settings
from app.domain.models.message import LLMMessage, Role, ToolCall
from app.infrastructure.external.llm.langchain_llm import (
    ATLARA_API_BASE,
    NODECODE_API_BASE,
    ORCAROUTER_API_BASE,
    LangchainLLM,
)


def _gateway() -> LangchainLLM:
    # init_chat_model only constructs the client; no network call is made here.
    # Explicit Settings so the test never depends on host env vars (API_KEY).
    return LangchainLLM(settings=Settings(api_key="test"))


class TestToLangChain:
    def test_all_roles_converted(self):
        gw = _gateway()
        msgs = [
            LLMMessage.system("sys"),
            LLMMessage.user("hi"),
            LLMMessage.assistant("", tool_calls=[ToolCall(id="c1", name="shell_exec", args={"cmd": "ls"})]),
            LLMMessage.tool(tool_call_id="c1", name="shell_exec", content="{}"),
        ]
        lc = gw._to_langchain(msgs)
        assert isinstance(lc[0], SystemMessage)
        assert isinstance(lc[1], HumanMessage)
        assert isinstance(lc[2], AIMessage)
        assert lc[2].tool_calls[0]["name"] == "shell_exec"
        assert lc[2].tool_calls[0]["args"] == {"cmd": "ls"}
        assert isinstance(lc[3], ToolMessage)
        assert lc[3].tool_call_id == "c1"


class TestFromLangChain:
    def test_ai_message_with_tool_calls(self):
        gw = _gateway()
        ai = AIMessage(
            content="",
            tool_calls=[{"name": "file_read", "args": {"file": "/a"}, "id": "c2", "type": "tool_call"}],
        )
        m = gw._from_langchain(ai)
        assert m.role == Role.ASSISTANT
        assert m.tool_calls[0].name == "file_read"
        assert m.tool_calls[0].args == {"file": "/a"}
        assert m.tool_calls[0].id == "c2"

    def test_plain_ai_message(self):
        gw = _gateway()
        m = gw._from_langchain(AIMessage(content="hello"))
        assert m.role == Role.ASSISTANT and m.content == "hello" and m.tool_calls == []


class TestRoundTrip:
    def test_domain_to_lc_to_domain_preserves_tool_calls(self):
        gw = _gateway()
        original = LLMMessage.assistant(
            "text", tool_calls=[ToolCall(id="c3", name="info_search_web", args={"query": "x"})]
        )
        lc = gw._to_langchain([original])[0]
        back = gw._from_langchain(lc)
        assert back.content == "text"
        assert back.tool_calls[0].name == "info_search_web"
        assert back.tool_calls[0].args == {"query": "x"}
        assert back.tool_calls[0].id == "c3"


class TestOrcaRouterProvider:
    """OrcaRouter is wired as a named provider backed by ChatOpenAI."""

    def test_orcarouter_defaults_to_orca_base_url(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="test",
                model_provider="orcarouter",
                model_name="anthropic/claude-sonnet-4.5",
            )
        )
        assert gw._model.openai_api_base == ORCAROUTER_API_BASE
        assert gw._model.model_name == "anthropic/claude-sonnet-4.5"

    def test_orcarouter_respects_explicit_api_base(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="test",
                model_provider="orcarouter",
                model_name="anthropic/claude-sonnet-4.5",
                api_base="https://selfhost.example.com/v1",
            )
        )
        assert gw._model.openai_api_base == "https://selfhost.example.com/v1"


class TestNodecodeProvider:
    """Nodecode is wired as a named provider backed by ChatOpenAI."""

    def test_nodecode_defaults_to_nodecode_base_url(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="sk-nc-test",
                model_provider="nodecode",
                model_name="nodecode-cyber-v1",
            )
        )
        assert gw._model.openai_api_base == NODECODE_API_BASE
        assert gw._model.model_name == "nodecode-cyber-v1"
        assert gw._model.openai_api_key.get_secret_value() == "sk-nc-test"

    def test_nodecode_respects_explicit_api_base(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="sk-nc-test",
                model_provider="nodecode",
                model_name="nodecode-cyber-v1",
                api_base="https://proxy.example.com/v1",
            )
        )
        assert gw._model.openai_api_base == "https://proxy.example.com/v1"

    def test_nodecode_provider_is_case_insensitive(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="sk-nc-test",
                model_provider="Nodecode",
                model_name="nodecode-cyber-v1",
            )
        )
        assert gw._model.openai_api_base == NODECODE_API_BASE


class TestAtlaraProvider:
    """Atlara is wired as a named provider backed by ChatOpenAI."""

    def test_atlara_defaults_to_atlara_base_url(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="atlara-test",
                model_provider="atlara",
                model_name="DeepSeek-V4.1-Flash",
            )
        )
        assert gw._model.openai_api_base == ATLARA_API_BASE
        assert gw._model.model_name == "DeepSeek-V4.1-Flash"
        assert gw._model.openai_api_key.get_secret_value() == "atlara-test"

    def test_atlara_respects_explicit_api_base(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="atlara-test",
                model_provider="atlara",
                model_name="DeepSeek-V4.1-Flash",
                api_base="https://proxy.example.com/v1",
            )
        )
        assert gw._model.openai_api_base == "https://proxy.example.com/v1"


@pytest.mark.parametrize("provider,expected", [
    ("orcarouter", ORCAROUTER_API_BASE),
    ("nodecode", NODECODE_API_BASE),
    ("atlara", ATLARA_API_BASE),
])
def test_blank_gateway_override_uses_provider_default(provider, expected):
    gw = LangchainLLM(settings=Settings(model_provider=provider, api_key="test", api_base="  "))
    assert gw._model.openai_api_base == expected


@pytest.mark.parametrize("provider", ["orcarouter", "nodecode", "atlara"])
@pytest.mark.parametrize("key", [None, "", "  "])
def test_named_gateway_never_inherits_openai_key(monkeypatch, provider, key):
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    with pytest.raises(ValueError, match=f"API_KEY is required for {provider}"):
        LangchainLLM(settings=Settings(model_provider=provider, api_key=key))


@pytest.mark.parametrize("provider,model,override,endpoint", [
    ("atlara", "DeepSeek-V4.1-Flash", "  https://proxy.example.com/tenant/v1/chat/completions///  ",
     "https://proxy.example.com/tenant/v1/chat/completions"),
])
def test_gateway_sends_one_chat_path_and_the_configured_key(monkeypatch, provider, model, override, endpoint):
    sent = []

    def send(self, request, **kwargs):
        sent.append((request.method, str(request.url), request.headers["authorization"]))
        assert json.loads(request.content)["model"] == model
        return httpx.Response(200, request=request, json={
            "id": "offline",
            "object": "chat.completion",
            "created": 1,
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                         "finish_reason": "stop"}],
        })

    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    monkeypatch.setattr(httpx.Client, "send", send)
    gw = LangchainLLM(settings=Settings(
        model_provider=provider, model_name=model, api_key="test", api_base=override,
    ))
    assert gw._model.invoke("hi").content == "ok"
    assert sent == [("POST", endpoint, "Bearer test")]


def test_message_content_blocks_preserve_only_visible_text():
    msg = AIMessage(content=[
        {"type": "text", "text": "Hello"},
        {"type": "reasoning", "summary": []},
        {"type": "text", "text": " there"},
    ])
    assert _gateway()._from_langchain(msg).content == "Hello there"
