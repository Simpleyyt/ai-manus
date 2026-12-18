"""Unit tests for the LangChain LLM gateway message translation.

Ensures the infrastructure gateway correctly converts between domain
:class:`LLMMessage` objects and LangChain message objects in both directions,
which is the boundary that keeps LangChain out of the domain.
"""
from langchain.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.core.config import Settings
from app.domain.models.message import LLMMessage, Role, ToolCall
from app.infrastructure.external.llm.langchain_llm import (
    ATLARA_API_BASE,
    BF16_API_BASE,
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


class TestBf16Provider:
    """bf16.ai is wired as a named provider backed by ChatOpenAI."""

    def test_bf16_defaults_to_bf16_base_url(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="bf16-test",
                model_provider="bf16",
                model_name="bf16/auto",
            )
        )
        assert gw._model.openai_api_base == BF16_API_BASE
        assert gw._model.model_name == "bf16/auto"
        assert gw._model.openai_api_key.get_secret_value() == "bf16-test"

    def test_bf16_preserves_routed_model_id(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="bf16-test",
                model_provider="bf16",
                model_name="bf16/auto:coding",
            )
        )
        assert gw._model.openai_api_base == BF16_API_BASE
        assert gw._model.model_name == "bf16/auto:coding"

    def test_bf16_respects_explicit_api_base(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="bf16-test",
                model_provider="bf16",
                model_name="deepseek/deepseek-v4.1-flash-uncensored",
                api_base="https://proxy.example.com/v1",
            )
        )
        assert gw._model.openai_api_base == "https://proxy.example.com/v1"

    def test_bf16_provider_is_case_insensitive(self):
        gw = LangchainLLM(
            settings=Settings(
                api_key="bf16-test",
                model_provider="BF16",
                model_name="bf16/auto",
            )
        )
        assert gw._model.openai_api_base == BF16_API_BASE
