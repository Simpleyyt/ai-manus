import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.config import get_settings
from app.domain.services.flows.plan_act import PlanActFlow
from app.domain.services.tools.base import describe_toolkits
from app.domain.services.tools.claude_mem import ClaudeMemToolkit
from app.domain.services.tools.message import MessageToolkit
from app.infrastructure.external.memory import get_memory_provider
from app.infrastructure.external.memory.claude_mem import (
    USER_AGENT,
    ClaudeMemClient,
    redact_metadata,
    redact_sensitive_text,
)
from tests.harness import (
    FakeAgentRepository,
    FakeSandbox,
    FakeSession,
    FakeSessionRepository,
    ScriptedLLM,
    build_plan_act_flow,
)


class _LoopbackWorker:
    """Real 127.0.0.1:0 HTTP mock worker recording requests for assertions."""

    def __init__(self, handler_fn):
        self.requests: List[Dict[str, Any]] = []
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                raw_body = self.rfile.read(length) if length > 0 else b""
                parsed = urlsplit(self.path)
                req = {
                    "method": method,
                    "path": parsed.path,
                    "query": parse_qs(parsed.query),
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": json.loads(raw_body.decode("utf-8")) if raw_body else None,
                }
                parent.requests.append(req)
                status, resp_headers, payload = handler_fn(req)
                self.send_response(status)
                for k, v in resp_headers.items():
                    self.send_header(k, v)
                if isinstance(payload, (dict, list)):
                    body_bytes = json.dumps(payload).encode("utf-8")
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body_bytes)))
                    self.end_headers()
                    self.wfile.write(body_bytes)
                else:
                    body_bytes = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
                    self.send_header("Content-Length", str(len(body_bytes)))
                    self.end_headers()
                    self.wfile.write(body_bytes)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_LoopbackWorker":
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def _assert_safe_headers(headers: Dict[str, str], expected_token: Optional[str] = None) -> None:
    assert headers.get("user-agent") == USER_AGENT
    assert "origin" not in headers
    assert "referer" not in headers
    assert not any(k.startswith("sec-fetch-") for k in headers)
    if expected_token:
        assert headers.get("x-claude-mem-token") == expected_token
        assert headers.get("authorization") == f"Bearer {expected_token}"
    else:
        assert "x-claude-mem-token" not in headers
        assert "authorization" not in headers


def test_loopback_url_validation():
    assert ClaudeMemClient("http://127.0.0.1:37777/").base_url == "http://127.0.0.1:37777"
    assert ClaudeMemClient("http://localhost:37777").base_url == "http://localhost:37777"
    assert ClaudeMemClient("http://[::1]:37777").base_url == "http://[::1]:37777"

    for bad_url in (
        "",
        "ftp://127.0.0.1:37777",
        "http://example.com:37777",
        "https://10.0.0.5:37777",
        "http://user:pass@127.0.0.1:37777",
        "http://127.0.0.1:37777?foo=bar",
    ):
        with pytest.raises(ValueError):
            ClaudeMemClient(bad_url)

    remote = ClaudeMemClient("https://memory.internal:37777", allow_remote=True)
    assert remote.base_url == "https://memory.internal:37777"


def test_redaction_nested_unclosed_and_secrets_recursive():
    nested = "before <pri<private>inner</private>vate>hidden</private> after"
    assert redact_sensitive_text(nested) == "before  after"

    unclosed = "keep <PRIVATE>secret tail <private>nested</private> still secret"
    assert redact_sensitive_text(unclosed) == "keep "

    reconstructed_unclosed = "ok <pri<Private>x</Private>vate>tail_leak"
    assert redact_sensitive_text(reconstructed_unclosed) == "ok "

    secrets_text = (
        "auth bearer TokEn_AbC12345 "
        "openai sk-proj-AbCdEf1234567890 "
        "gh1 ghp_1234567890abcdef "
        "gh2 gho_1234567890abcdef "
        "google AIzaSyDummyKey123456 "
        "aws AKIAIOSFODNN7EXAMPLE "
        "slack xoxb-123456789-abcdef "
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"
    )
    scrubbed = redact_sensitive_text(secrets_text)
    for leaked in (
        "TokEn_AbC12345",
        "sk-proj-AbCdEf1234567890",
        "ghp_1234567890abcdef",
        "gho_1234567890abcdef",
        "AIzaSyDummyKey123456",
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-123456789-abcdef",
        "MIIEowIBAAKCAQEA",
    ):
        assert leaked not in scrubbed

    meta = {
        "key_<private>secret</private>_name": "Bearer secretToken123",
        "nested": ["ghp_1234567890abcdef", {"sub": "<Private>unclosed secret"}],
        "count": 3,
    }
    clean_meta = redact_metadata(meta)
    assert "key__name" in clean_meta
    assert "secretToken123" not in clean_meta["key__name"]
    assert "ghp_1234567890abcdef" not in clean_meta["nested"][0]
    assert clean_meta["nested"][1]["sub"] == ""
    assert clean_meta["count"] == 3


async def test_loopback_health_and_offline_degradation():
    def handler(req: Dict[str, Any]) -> Tuple[int, Dict[str, str], Any]:
        assert req["path"] == "/api/health"
        return 200, {}, {"status": "ok", "version": "17.18.1"}

    with _LoopbackWorker(handler) as worker:
        client = ClaudeMemClient(worker.base_url, token="tok-123")
        res = await client.health()
        assert res.success is True
        assert res.data == {"status": "ok", "version": "17.18.1"}
        _assert_safe_headers(worker.requests[0]["headers"], expected_token="tok-123")

    # Closed port must degrade gracefully without raising.
    offline_client = ClaudeMemClient(f"http://127.0.0.1:{worker.port}")
    offline_res = await offline_client.health()
    assert offline_res.success is False
    assert offline_res.data == {"status": "offline"}


async def test_progressive_disclosure_semantic_threshold_timeline_and_batch_shapes():
    batch_as_list = True

    def handler(req: Dict[str, Any]) -> Tuple[int, Dict[str, str], Any]:
        path = req["path"]
        if path == "/api/search":
            q = req["query"].get("query", [""])[0]
            if q == "direct hit":
                return 200, {}, {
                    "observations": [
                        {"id": 10, "project": "proj-a", "title": "Direct match"},
                        {"id": 99, "project": "proj-b", "title": "Cross-project leak"},
                    ],
                    "sessions": [{"id": 1, "project": "proj-a"}, {"id": 2, "project": "proj-b"}],
                    "prompts": [{"id": 3, "project": "proj-a"}, {"id": 4, "project": None}],
                    "totalResults": 2,
                    "query": q,
                }
            return 200, {}, {"observations": [], "sessions": [], "prompts": [], "totalResults": 0, "query": q}
        if path == "/api/context/semantic":
            return 200, {}, {
                "context": "## Relevant Past Work\n- #42 Decision on auth\n- #43 Fix race",
                "count": 2,
            }
        if path == "/api/timeline":
            return 200, {}, {
                "content": [{"type": "text", "text": "Timeline around #42 and #44"}]
            }
        if path == "/api/observations/batch":
            requested_ids = set((req["body"] or {}).get("ids") or [])
            items = [
                o
                for o in [
                    {"id": 42, "project": "proj-a", "text": "Use PKCE"},
                    {"id": 43, "project": "proj-a", "text": "Fix lock"},
                    {"id": 88, "project": "proj-b", "text": "Leaked row"},
                ]
                if o["id"] in requested_ids
            ]
            if batch_as_list:
                return 200, {}, items
            return 200, {}, {"observations": items}
        return 404, {}, {"error": "unknown"}

    with _LoopbackWorker(handler) as worker:
        client = ClaudeMemClient(worker.base_url)

        # Short query (< 3 chars) MUST NOT trigger /api/context/semantic.
        short_res = await client.search(query="ab", project="proj-a")
        assert short_res.success is True
        assert [r["path"] for r in worker.requests] == ["/api/search"]

        # >= 3 chars with 0 Step-1 IDs triggers semantic fallback + recall does 3 steps.
        worker.requests.clear()
        recall_res = await client.recall(query="auth flow", project="proj-a", limit=5)
        assert recall_res.success is True
        assert [r["path"] for r in worker.requests] == [
            "/api/search",
            "/api/context/semantic",
            "/api/timeline",
            "/api/observations/batch",
        ]
        for req in worker.requests:
            _assert_safe_headers(req["headers"])

        sem_req = worker.requests[1]
        assert sem_req["body"] == {
            "q": "auth flow",
            "project": "proj-a",
            "limit": 5,
            "format": "index",
        }
        tl_req = worker.requests[2]
        assert tl_req["query"]["anchor"] == ["42"]
        assert "query" not in tl_req["query"]

        batch_req = worker.requests[3]
        assert batch_req["body"]["countAccess"] is False
        assert batch_req["body"]["ids"] == [42, 43]
        assert [o["id"] for o in recall_res.data["observations"]] == [42, 43]

        # Also verify {"observations": [...]} response shape and defensive filtering on search.
        batch_as_list = False
        worker.requests.clear()
        search_res = await client.search(query="direct hit", project="proj-a", obs_type="decision")
        assert search_res.success is True
        assert [o["id"] for o in search_res.data["observations"]] == [10]
        assert [s["id"] for s in search_res.data["sessions"]] == [1]
        assert [p["id"] for p in search_res.data["prompts"]] == [3]
        assert worker.requests[0]["query"]["format"] == ["json"]
        assert worker.requests[0]["query"]["type"] == ["decision"]

        batch_obj_res = await client.get_observations(ids=[42, 88], project="proj-a")
        assert batch_obj_res.success is True
        assert [o["id"] for o in batch_obj_res.data["observations"]] == [42]

        # Also verify timeline with query= (anchor XOR query).
        worker.requests.clear()
        tl_query_res = await client.timeline(project="proj-a", query="auth flow")
        assert tl_query_res.success is True
        assert worker.requests[0]["query"]["query"] == ["auth flow"]
        assert "anchor" not in worker.requests[0]["query"]
        assert tl_query_res.data["ids"] == [42, 44]


async def test_project_fail_closed_and_timeline_anchor_xor_query():
    called = 0

    def transport_handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called += 1
        return httpx.Response(200, json={})

    client = ClaudeMemClient("http://127.0.0.1:37777", transport=httpx.MockTransport(transport_handler))

    for bad_project in (None, "", "   "):
        assert not (await client.search("hello", bad_project)).success  # type: ignore[arg-type]
        assert not (await client.timeline(bad_project, anchor=1)).success  # type: ignore[arg-type]
        assert not (await client.get_observations([1], bad_project)).success  # type: ignore[arg-type]
        assert not (await client.recall("hello", bad_project)).success  # type: ignore[arg-type]
        assert not (await client.save_memory("note", bad_project)).success  # type: ignore[arg-type]

    # Timeline must reject both anchor and query, or neither.
    assert not (await client.timeline("proj-a", anchor=1, query="q")).success
    assert not (await client.timeline("proj-a")).success
    assert not (await client.timeline("proj-a", anchor=0)).success
    assert not (await client.timeline("proj-a", anchor=True)).success  # type: ignore[arg-type]
    assert called == 0


async def test_save_memory_redacts_and_skips_empty_after_redaction():
    def handler(req: Dict[str, Any]) -> Tuple[int, Dict[str, str], Any]:
        return 200, {}, {"status": "saved", "id": 101}

    with _LoopbackWorker(handler) as worker:
        client = ClaudeMemClient(worker.base_url, token="my-worker-token")

        # Empty after redaction must NOT send POST.
        skipped = await client.save_memory(
            text="  <private>top secret</private> <PRIVATE>unclosed  ",
            project="proj-a",
        )
        assert skipped.success is False
        assert skipped.data == {"saved": False, "skipped": True}
        assert worker.requests == []

        # Valid content is redacted across text, title, and metadata before POST.
        saved = await client.save_memory(
            text="Use sqlite FTS5 <private>sk-ant-secret12345</private> token ghp_abcdef123456",
            project="proj-a",
            title="Decision Bearer secretBearer99",
            metadata={"api_sk-12345678": "<Private>hidden"},
            cwd="/workspace/repo",
        )
        assert saved.success is True
        assert len(worker.requests) == 1
        req = worker.requests[0]
        assert req["path"] == "/api/memory/save"
        _assert_safe_headers(req["headers"], expected_token="my-worker-token")
        body = req["body"]
        assert body["project"] == "proj-a"
        assert body["cwd"] == "/workspace/repo"
        assert "sk-ant-secret12345" not in body["text"]
        assert "ghp_abcdef123456" not in body["text"]
        assert "secretBearer99" not in body["title"]
        assert "hidden" not in json.dumps(body["metadata"])


async def test_redirect_blocked_and_response_size_bounded():
    def redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

    client = ClaudeMemClient("http://127.0.0.1:37777", transport=httpx.MockTransport(redirect_handler))
    res = await client.health()
    assert res.success is False

    def huge_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"observations": "' + b"x" * 2048 + b'"}')

    bounded_client = ClaudeMemClient(
        "http://127.0.0.1:37777",
        max_response_bytes=256,
        transport=httpx.MockTransport(huge_handler),
    )
    bounded_res = await bounded_client.search("query", project="proj-a")
    assert bounded_res.success is False
    assert "max_response_bytes" in (bounded_res.message or "")


async def test_toolkit_schemas_and_opt_in_config_and_flow(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.delenv("CLAUDE_MEM_ENABLED", raising=False)
    get_settings.cache_clear()
    get_memory_provider.cache_clear()
    try:
        assert get_memory_provider() is None

        # Default PlanActFlow must not attach ClaudeMemToolkit.
        default_flow = build_plan_act_flow(ScriptedLLM([]))
        assert "claude_mem" not in describe_toolkits(default_flow.executor.toolkits)

        monkeypatch.setenv("CLAUDE_MEM_ENABLED", "true")
        monkeypatch.setenv("CLAUDE_MEM_URL", "http://127.0.0.1:37777")
        get_settings.cache_clear()
        get_memory_provider.cache_clear()
        provider = get_memory_provider()
        assert isinstance(provider, ClaudeMemClient)

        toolkit = ClaudeMemToolkit(provider, default_project="default-proj")
        schemas = toolkit.get_tool_schemas()
        names = {s["function"]["name"] for s in schemas}
        assert names == {
            "claude_mem_health",
            "claude_mem_search",
            "claude_mem_timeline",
            "claude_mem_get_observations",
            "claude_mem_recall",
            "claude_mem_save",
        }
        for schema in schemas:
            params = schema["function"]["parameters"]
            assert "brief" in params["properties"]
            assert "brief" in params["required"]

        # Explicit whitespace project fails closed even when default_project is set.
        bad = await toolkit.claude_mem_search(query="abc", project="   ")
        assert bad.success is False

        # Opt-in PlanActFlow includes ClaudeMemToolkit when memory_provider is passed.
        opt_in_flow = PlanActFlow(
            agent_id="agent-1",
            agent_repository=FakeAgentRepository(),
            session_id="session-1",
            session_repository=FakeSessionRepository(FakeSession()),
            sandbox=FakeSandbox(),
            browser=object(),
            mcp_tool=MessageToolkit(),
            llm=ScriptedLLM([]),
            memory_provider=provider,
            memory_project="default-proj",
        )
        assert "claude_mem" in describe_toolkits(opt_in_flow.executor.toolkits)
    finally:
        get_settings.cache_clear()
        get_memory_provider.cache_clear()
