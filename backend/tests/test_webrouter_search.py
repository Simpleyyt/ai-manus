from types import SimpleNamespace

from app.infrastructure.external.search.webrouter_search import WebRouterSearchEngine


class _FakeRouter:
    def __init__(self, captured: dict, results=None, error: Exception | None = None):
        self._captured = captured
        self._results = results or []
        self._error = error

    async def __aenter__(self):
        self._captured["entered"] = True
        return self

    async def __aexit__(self, *exc):
        self._captured["closed"] = True
        return False

    async def search(self, query, **kwargs):
        self._captured["query"] = query
        self._captured["kwargs"] = kwargs
        if self._error:
            raise self._error
        return SimpleNamespace(provider="nimble", results=self._results)


def _item(url, title="", description=""):
    return SimpleNamespace(url=url, title=title, description=description)


async def test_maps_results_and_date_range():
    captured: dict = {}
    results = [
        _item("https://a.example", "A", "sa"),
        _item("https://b.example", "", "db"),
        _item("", "no url", "x"),
    ]
    engine = WebRouterSearchEngine(router_factory=lambda: _FakeRouter(captured, results))

    result = await engine.search("python", date_range="past_week")

    assert captured["query"] == "python"
    assert captured["kwargs"] == {"max_results": 10, "timeout": 30.0, "data_apis": False, "recency": "week"}
    assert captured["closed"]
    assert result.success
    assert result.data.total_results == 2
    assert [(r.title, r.link, r.snippet) for r in result.data.results] == [
        ("A", "https://a.example", "sa"),
        ("https://b.example", "https://b.example", "db"),
    ]


async def test_all_date_range_sends_no_recency():
    captured: dict = {}
    engine = WebRouterSearchEngine(router_factory=lambda: _FakeRouter(captured))

    result = await engine.search("python", date_range="all")

    assert "recency" not in captured["kwargs"]
    assert result.success
    assert result.data.results == []


async def test_error_returns_failed_tool_result():
    captured: dict = {}
    engine = WebRouterSearchEngine(
        router_factory=lambda: _FakeRouter(captured, error=RuntimeError("all providers failed"))
    )

    result = await engine.search("python")

    assert not result.success
    assert "WebRouter Search failed" in result.message
    assert result.data.total_results == 0
    assert captured["closed"]


def test_default_router_is_keyless(monkeypatch):
    import sys
    import types

    calls: dict = {}

    class FakeAsyncWebRouter:
        def __init__(self, **kwargs):
            calls["kwargs"] = kwargs

    monkeypatch.setitem(sys.modules, "web_router", types.SimpleNamespace(AsyncWebRouter=FakeAsyncWebRouter))
    monkeypatch.setenv("TAVILY_API_KEY", "should-not-be-used")

    from app.infrastructure.external.search.webrouter_search import _default_router_factory

    _default_router_factory()

    assert calls["kwargs"] == {"use_environment": False}


def test_factory_builds_webrouter_without_key(monkeypatch):
    from app.core.config import get_settings
    from app.infrastructure.external.search import get_search_engine

    monkeypatch.setenv("API_KEY", "test-llm-key")
    monkeypatch.setenv("SEARCH_PROVIDER", "webrouter")
    get_settings.cache_clear()
    get_search_engine.cache_clear()
    try:
        engine = get_search_engine()
        assert isinstance(engine, WebRouterSearchEngine)
    finally:
        get_settings.cache_clear()
        get_search_engine.cache_clear()
