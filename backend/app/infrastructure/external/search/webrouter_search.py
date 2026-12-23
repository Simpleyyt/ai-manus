from typing import Any, Callable, Optional
import logging

from app.domain.external.search import SearchEngine
from app.domain.models.search import SearchResultItem, SearchResults
from app.domain.models.tool_result import ToolResult

logger = logging.getLogger(__name__)

# Maps generic date_range values to WebRouter recency values.
# WebRouter has no hour granularity, so past_hour uses the smallest window (day).
_DATE_RANGE_MAP = {
    "past_hour": "day",
    "past_day": "day",
    "past_week": "week",
    "past_month": "month",
    "past_year": "year",
}


def _default_router_factory() -> Any:
    from web_router import AsyncWebRouter

    # use_environment=False: never read provider API keys from the environment,
    # so this engine stays keyless even if other *_API_KEY variables are set.
    return AsyncWebRouter(use_environment=False)


class WebRouterSearchEngine(SearchEngine):
    """Search engine implementation using WebRouter (https://github.com/Nimbleway/webrouter).

    WebRouter needs no API key: it tries keyless search providers in order
    until one answers, so one provider being down or rate-limited does not
    leave the agent without results. Each query goes to the providers it
    tries. It never reads provider API keys from the environment.
    """

    def __init__(
        self,
        timeout: float = 30.0,
        router_factory: Optional[Callable[[], Any]] = None,
    ):
        self.timeout = timeout
        self._router_factory = router_factory or _default_router_factory

    async def search(
        self,
        query: str,
        date_range: Optional[str] = None,
    ) -> ToolResult[SearchResults]:
        """Search web pages using WebRouter.

        Args:
            query: Search query
            date_range: Optional time range filter (past_hour/past_day/past_week/past_month/past_year/all)

        Returns:
            Search results
        """
        kwargs: dict = {
            "max_results": 10,
            "timeout": self.timeout,
            "data_apis": False,
        }
        if date_range and date_range != "all":
            recency = _DATE_RANGE_MAP.get(date_range)
            if recency:
                kwargs["recency"] = recency

        try:
            async with self._router_factory() as router:
                response = await router.search(query, **kwargs)

            search_results: list[SearchResultItem] = []
            for item in response.results:
                link = item.url or ""
                if not link:
                    continue
                search_results.append(
                    SearchResultItem(
                        title=item.title or link,
                        link=link,
                        snippet=item.description or "",
                    )
                )

            results = SearchResults(
                query=query,
                date_range=date_range,
                total_results=len(search_results),
                results=search_results,
            )
            return ToolResult(success=True, data=results)

        except Exception as e:
            logger.error(f"WebRouter Search failed: {e}")
            error_results = SearchResults(
                query=query,
                date_range=date_range,
                total_results=0,
                results=[],
            )
            return ToolResult(
                success=False,
                message=f"WebRouter Search failed: {e}",
                data=error_results,
            )


if __name__ == "__main__":
    import asyncio

    async def test():
        engine = WebRouterSearchEngine()
        result = await engine.search("Python programming")

        if result.success:
            print(f"Found {len(result.data.results)} results")
            for i, item in enumerate(result.data.results[:5]):
                print(f"{i + 1}. {item.title}")
                print(f"   {item.link}")
                print(f"   {item.snippet[:100]}")
                print()
        else:
            print(f"Search failed: {result.message}")

    asyncio.run(test())
