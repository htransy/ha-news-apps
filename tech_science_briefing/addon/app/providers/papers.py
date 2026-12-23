"""API khoa học chính thức: Europe PMC, arXiv, Crossref."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from html import unescape

from .base import Hit, PaperMetadataProvider, ProviderError
from .feeds import parse_feed
from .http import HttpClient, SafeFetcher
from .resilience import CircuitBreaker, with_retry


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


class EuropePMC(PaperMetadataProvider):
    """query là biểu thức Europe PMC, ví dụ JOURNAL:"Nature Medicine"."""

    name = "europepmc"
    URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

    def __init__(self, client: HttpClient):
        self.client, self.breaker = client, CircuitBreaker()

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        today = datetime.now(UTC).date()
        full = (f"({query}) AND HAS_ABSTRACT:y AND "
                f"FIRST_PDATE:[{today - timedelta(days=days)} TO {today}]")
        data = await with_retry(lambda: self.client.json(
            "GET", self.URL, params={"query": full, "format": "json", "resultType": "core",
                                     "pageSize": str(count)}),
            retries=self.client.retries, breaker=self.breaker)
        hits = []
        for r in (data.get("resultList") or {}).get("result", []):
            abstract = _clean(r.get("abstractText", ""))
            if len(abstract) < 200:
                continue
            url = (f"https://doi.org/{r['doi']}" if r.get("doi")
                   else f"https://europepmc.org/article/{r.get('source')}/{r.get('id')}")
            journal = ((r.get("journalInfo") or {}).get("journal") or {}).get("title", "")
            kind = "PREPRINT" if r.get("source") == "PPR" else "PEER_REVIEWED"
            hits.append(Hit(url, _clean(r.get("title", "")), abstract,
                            r.get("firstPublicationDate"), journal or "Europe PMC", kind, True))
        return hits


class Arxiv(PaperMetadataProvider):
    """query là biểu thức arXiv, ví dụ cat:quant-ph."""

    name = "arxiv"
    URL = "https://export.arxiv.org/api/query"

    PAUSE = 3.0  # arXiv yêu cầu một kết nối và cách nhau 3 giây

    def __init__(self, fetcher: SafeFetcher):
        self.fetcher, self._lock, self._next = fetcher, asyncio.Lock(), 0.0

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        async with self._lock:
            await asyncio.sleep(max(0.0, self._next - time.monotonic()))
            try:
                return await self._search(query, count)
            finally:
                self._next = time.monotonic() + self.PAUSE

    async def _search(self, query: str, count: int) -> list[Hit]:
        q = query.replace(" ", "+")
        page = await self.fetcher.fetch(
            f"{self.URL}?search_query={q}&sortBy=submittedDate&sortOrder=descending"
            f"&max_results={count}", feed=True)
        hits = parse_feed(page.text)
        for h in hits:
            h.source_type, h.full_text, h.publisher = "PREPRINT", True, "arXiv"
            h.url = h.url.replace("http://", "https://")
        return hits


class Crossref(PaperMetadataProvider):
    """query là tên tạp chí. Thường không có tóm tắt nên vẫn phải mở trang gốc."""

    name = "crossref"
    URL = "https://api.crossref.org/works"

    def __init__(self, client: HttpClient):
        self.client, self.breaker = client, CircuitBreaker()

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        since = datetime.now(UTC).date() - timedelta(days=days)
        data = await with_retry(lambda: self.client.json(
            "GET", self.URL, params={
                "filter": f"container-title:{query},from-pub-date:{since},type:journal-article",
                "rows": str(count), "select": "DOI,title,abstract,published,container-title"}),
            retries=self.client.retries, breaker=self.breaker)
        hits = []
        for r in (data.get("message") or {}).get("items", []):
            parts = ((r.get("published") or {}).get("date-parts") or [[]])[0]
            date = "-".join(f"{p:02d}" for p in parts) if len(parts) == 3 else None
            abstract = _clean(r.get("abstract", ""))
            hits.append(Hit(f"https://doi.org/{r['DOI']}", _clean((r.get("title") or [""])[0]),
                            abstract, date, (r.get("container-title") or [query])[0],
                            "PEER_REVIEWED", len(abstract) >= 200))
        return hits


class GitHubReleases(PaperMetadataProvider):
    """query là "chủ/kho". robots.txt của GitHub cấm đọc trang releases nên dùng REST API công khai."""

    name = "github"
    URL = "https://api.github.com/repos/{}/releases"

    def __init__(self, client: HttpClient):
        self.client, self.breaker = client, CircuitBreaker()

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        rows = await with_retry(lambda: self.client.json(
            "GET", self.URL.format(query), params={"per_page": str(count)},
            headers={"Accept": "application/vnd.github+json"}),
            retries=self.client.retries, breaker=self.breaker)
        hits = []
        for r in rows if isinstance(rows, list) else []:
            if r.get("draft"):
                continue
            title = f"{query.split('/')[1]} {r.get('name') or r.get('tag_name')}"
            if r.get("prerelease"):
                title += " (pre-release)"
            hits.append(Hit(r["html_url"], title, f"Released. {_clean(r.get('body') or '')}"[:4000],
                            r.get("published_at"), query))
        return hits


__all__ = ["Arxiv", "Crossref", "EuropePMC", "GitHubReleases", "ProviderError"]
