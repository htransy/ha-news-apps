"""API tìm kiếm chính thức: Brave Search và Tavily. Không cào trang kết quả của Google."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .base import Hit, ProviderError, SearchProvider
from .http import HttpClient
from .resilience import CircuitBreaker, with_retry


def _range(days: int) -> tuple[str, str]:
    today = datetime.now(UTC).date()
    return (today - timedelta(days=days)).isoformat(), today.isoformat()


class BraveSearch(SearchProvider):
    name = "brave"
    URL = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, client: HttpClient, key: str):
        self.client, self._key, self.breaker = client, key, CircuitBreaker()

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        start, end = _range(days)
        data = await with_retry(lambda: self.client.json(
            "GET", self.URL,
            params={"q": query, "count": min(count, 20), "freshness": f"{start}to{end}"},
            headers={"X-Subscription-Token": self._key, "Accept": "application/json"}),
            retries=self.client.retries, breaker=self.breaker)
        # page_age không nằm trong tài liệu nhập môn nên chỉ dùng khi có; thiếu thì đọc ngày từ trang.
        return [Hit(r["url"], r.get("title", ""), r.get("description", ""), r.get("page_age"))
                for r in (data.get("web") or {}).get("results", []) if r.get("url")]


class TavilySearch(SearchProvider):
    name = "tavily"
    URL = "https://api.tavily.com/search"

    def __init__(self, client: HttpClient, key: str):
        self.client, self._key, self.breaker = client, key, CircuitBreaker()

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        start, _ = _range(days)
        data = await with_retry(lambda: self.client.json(
            "POST", self.URL,
            json={"query": query, "topic": "general", "search_depth": "basic",
                  "max_results": min(count, 20), "start_date": start,
                  "include_published_date": True},
            headers={"Authorization": f"Bearer {self._key}"}),
            retries=self.client.retries, breaker=self.breaker)
        return [Hit(r["url"], r.get("title", ""), r.get("content", ""), r.get("published_date"))
                for r in data.get("results", []) if r.get("url")]


class FallbackSearch(SearchProvider):
    """Dùng provider dự phòng khi provider chính lỗi."""

    def __init__(self, primary: SearchProvider, backup: SearchProvider):
        self.primary, self.backup, self.name = primary, backup, primary.name

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        try:
            result = await self.primary.search(query, days=days, count=count)
            self.name = self.primary.name
        except ProviderError:
            result = await self.backup.search(query, days=days, count=count)
            self.name = self.backup.name
        return result
