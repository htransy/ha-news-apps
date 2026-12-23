"""Nghiên cứu theo nhóm: RSS + API + tìm kiếm -> chọn nguồn -> mở nguồn -> trích xuất."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from ..budget import FETCH, LLM, SEARCH, Budget, BudgetExceeded
from ..config import Settings
from ..evidence.extract import extract_batch
from ..evidence.store import EvidenceStore
from ..providers.base import Hit, ProviderError, Providers
from ..providers.feeds import parse_feed
from . import classify
from .catalog import FEEDS, GROUPS, QUERIES, SECTION_WORDS, Feed, Query
from .textproc import extract_page

LOG = logging.getLogger(__name__)
BATCH = 8
WINDOW_DAYS = 3
# Lỗi khiến provider không dùng được nữa trong lần chạy này.
FATAL = {"AUTH_OR_FORBIDDEN", "MODEL_NOT_FOUND", "QUOTA_EXCEEDED", "CIRCUIT_OPEN"}


def section_for(sections: tuple[int, ...], title: str, snippet: str) -> int:
    """Chọn mục hợp nhất theo từ khóa khi một nguồn phục vụ nhiều mục."""
    if len(sections) == 1:
        return sections[0]
    text = f"{title} {title} {snippet[:300]}"
    counts = {s: len(re.findall(SECTION_WORDS.get(s, r"$^"), text, re.I)) for s in sections}
    return max(sections, key=lambda s: counts[s])


def pick_entries(hits: list[Hit], now: datetime) -> list[Hit]:
    """Giữ tin trong cửa sổ (tối đa 40) và vài tin cũ nhất gần đó làm bằng chứng đã rà soát."""
    fresh, old = [], []
    for h in hits:
        state = classify.freshness(classify.parse_date(h.published), now)
        (old if state == "BACKGROUND" else fresh).append(h)
    return fresh[:40] + old[:5]


class Researcher:
    def __init__(self, store: EvidenceStore, budget: Budget, providers: Providers,
                 settings: Settings, checkpoint: Callable[[], None]):
        self.store, self.db, self.budget = store, store.db, budget
        self.providers, self.settings, self.checkpoint = providers, settings, checkpoint
        self.now: datetime = store.now

    @property
    def _phase(self) -> str:
        return self.db.value("SELECT phase FROM runs WHERE id=?", self.store.run_id)

    # -- Kế hoạch truy vấn -------------------------------------------------------
    def _text(self, q: Query) -> str:
        return q.text.replace("{my}", self.now.astimezone(self.settings.tz).strftime("%B %Y"))

    def pending_queries(self, group: str, sections: tuple[int, ...]) -> list[Query]:
        """Truy vấn chưa chạy, xen kẽ các mục, mẫu từng thất bại nhiều lần xếp cuối."""
        weak = {r["pattern"] for r in self.db.all(
            "SELECT pattern, SUM(lesson_type='FAILURE') f, SUM(lesson_type='SUCCESS') s "
            "FROM lessons GROUP BY pattern HAVING f >= 2 AND s = 0")}
        per: dict[int, list[Query]] = {s: [] for s in sections}
        for q in QUERIES:
            if q.group != group or q.section not in per:
                continue
            if q.api and q.api not in self.providers.papers:
                continue
            if not q.api and self.providers.search is None:
                continue
            if not self.store.query_done("API" if q.api else "SEARCH", self._text(q)):
                per[q.section].append(q)
        for items in per.values():
            items.sort(key=lambda q: q.text in weak)
        out = []
        while any(per.values()):
            for s in sections:
                if per[s]:
                    out.append(per[s].pop(0))
        return out

    # -- Thu thập ------------------------------------------------------------------
    async def _feed(self, feed: Feed, rnd: int) -> None:
        if self.store.query_done("FEED", feed.url):
            return
        self.budget.take(FETCH)
        qid = self.store.start_query(feed.group, feed.sections, "FEED", feed.url,
                                     feed.publisher, rnd)
        try:
            if feed.url.startswith("github:") and "github" in self.providers.papers:
                raw = await self.providers.papers["github"].search(
                    feed.url.removeprefix("github:"), days=WINDOW_DAYS, count=10)
            else:
                raw = parse_feed((await self.providers.fetcher.fetch(feed.url, feed=True)).text)
            hits = pick_entries(raw, self.now)
        except ProviderError as err:
            self.store.finish_query(qid, "ERROR", error=err.code)
            return
        with self.db.tx():
            for h in hits:
                h.publisher, h.source_type = feed.publisher, feed.source_type
                self.store.add_candidate(
                    feed.group, section_for(feed.sections, h.title, h.snippet), qid, h)
            self.store.finish_query(qid, "OK", len(hits))

    async def _query(self, q: Query, rnd: int) -> None:
        self.budget.take(SEARCH)
        kind = "API" if q.api else "SEARCH"
        provider = self.providers.papers[q.api] if q.api else self.providers.search
        assert provider is not None
        text = self._text(q)
        qid = self.store.start_query(q.group, (q.section,), kind, text, provider.name, rnd)
        try:
            hits = await provider.search(text, days=WINDOW_DAYS, count=10)
        except ProviderError as err:
            self.store.finish_query(qid, "ERROR", error=err.code)
            if kind == "SEARCH" and err.code in FATAL:
                self.budget.hit("SEARCH_UNAVAILABLE", error=err.code)
            return
        with self.db.tx():
            for h in hits:
                self.store.add_candidate(q.group, q.section, qid, h)
            self.store.finish_query(qid, "OK", len(hits), provider=provider.name)

    async def _open(self, row: Any) -> None:
        """Mở một ứng viên; không mở được thì dùng tóm tắt của RSS/API nếu đủ dài."""
        cid, snippet = row["id"], row["snippet"] or ""
        title, text, status = row["title"], "", 0
        published, reason = row["published_at"], ""
        if row["source_type"] in ("PEER_REVIEWED", "PREPRINT") and len(snippet) >= 600:
            text = snippet  # tóm tắt gốc từ API khoa học
        else:
            self.budget.take(FETCH)
            try:
                page = await self.providers.fetcher.fetch(row["url"])
                page_title, text, raw = extract_page(page.text)
                status, title = page.status, title or page_title
                page_date = classify.parse_date(raw)
                # Trang gốc cũ hơn ngày trong RSS hoặc kết quả tìm kiếm: tin trang gốc.
                if page_date and (not published or page_date[:10] < published[:10]):
                    published = page_date
            except ProviderError as err:
                reason = err.code
            if len(text) < 200 and len(snippet) >= 200:
                text, status = snippet, 0
        if len(text) < 150:
            self.store.set_candidate(cid, "FETCH_FAILED", reason or "Nội dung quá ngắn")
            return
        if classify.freshness(published, self.now) in ("BACKGROUND", "FUTURE"):
            self.store.set_candidate(cid, "REJECTED",
                                     f"Trang gốc ghi ngày {str(published)[:10]}, ngoài cửa sổ 3 ngày")
            return
        host = row["canonical_url"].split("/")[2]
        with self.db.tx():
            sid = self.store.save_source(
                url=row["url"], title=title, publisher=row["publisher"] or host,
                kind=row["source_type"], published=published, text=text, http_status=status)
            self.store.set_candidate(cid, "FETCHED", source_id=sid)

    async def _gather(self, jobs: list[Awaitable[None]]) -> None:
        """Chạy song song; chạm giới hạn thì dừng việc còn lại nhưng giữ kết quả đã có."""
        for r in await asyncio.gather(*jobs, return_exceptions=True):
            if isinstance(r, BudgetExceeded):
                LOG.info("%s", r)
            elif isinstance(r, BaseException):
                raise r

    # -- Trích xuất ------------------------------------------------------------------
    def _unextracted(self, group: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT c.id candidate_id, s.* FROM candidates c JOIN sources s ON s.id=c.source_id "
            "WHERE c.run_id=? AND c.group_id=? AND c.status='FETCHED' ORDER BY c.section_id, "
            "c.priority DESC", self.store.run_id, group)
        out = []
        for r in rows:
            d = dict(r, key=f"S{r['candidate_id']}")
            d["text"] = self.store.source_text(r["content_hash"])
            if d["text"]:
                out.append(d)
            else:
                self.store.set_candidate(r["candidate_id"], "FETCH_FAILED", "Cache nguồn đã bị dọn")
        return out

    async def extract(self, group: str, rnd: int, llm_reserve: int) -> None:
        llm = self.providers.llm
        if llm is None:
            self.budget.hit("LLM_UNAVAILABLE", error="Chưa cấu hình mô hình AI")
            return
        todo = self._unextracted(group)
        batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        while batches:
            self.checkpoint()
            batch = batches.pop(0)
            if self.budget.remaining(LLM) <= llm_reserve:
                self.db.audit(self.store.run_id, self._phase, "LLM_RESERVED",
                              f"{group}: giữ {llm_reserve} lượt AI cho các bước sau",
                              pending=len(batch))
                return
            try:
                self.budget.take(LLM)
                await extract_batch(self.store, llm, group, batch, rnd)
            except BudgetExceeded:
                return
            except ProviderError as err:
                self.db.audit(self.store.run_id, self._phase, "LLM_ERROR", err.code, group=group)
                if err.code in FATAL:
                    self.budget.hit("LLM_UNAVAILABLE", error=err.code)
                    return
                if err.code.startswith("LLM_STOP") and len(batch) > 1:
                    # Bị từ chối hoặc quá dài: chia đôi để một nguồn không làm hỏng cả lô.
                    half = len(batch) // 2
                    batches[:0] = [batch[:half], batch[half:]]
                elif err.code.startswith("LLM_STOP"):
                    self.store.set_candidate(batch[0]["candidate_id"], "REJECTED",
                                             f"Mô hình AI không xử lý được ({err.code})")

    # -- Điểm vào --------------------------------------------------------------------
    async def research(self, group: str, *, sections: tuple[int, ...] | None = None, rnd: int = 0,
                       max_queries: int | None = None, per_section: int = 3,
                       llm_reserve: int = 0) -> None:
        g = GROUPS[group]
        secs = sections or g.sections
        await self.collect(group, secs, rnd, g.initial_queries if max_queries is None else max_queries)
        picked: list[Any] = []
        for s in secs:
            quota = per_section + (3 if len(g.sections) == 1 else 0)
            picked += self.db.all(
                "SELECT * FROM candidates WHERE run_id=? AND group_id=? AND section_id=? AND "
                "status='NEW' ORDER BY priority DESC, id LIMIT ?",
                self.store.run_id, group, s, quota)
        await self._gather([self._open(r) for r in picked])
        self.checkpoint()
        await self.extract(group, rnd, llm_reserve)

    async def collect(self, group: str, secs: tuple[int, ...], rnd: int = 0,
                      limit: int | None = None) -> None:
        """Đọc RSS và chạy truy vấn, chỉ ghi ứng viên. limit=None: chạy mọi truy vấn còn lại."""
        await self._gather([self._feed(f, rnd) for f in FEEDS
                            if f.group == group and set(f.sections) & set(secs)])
        self.checkpoint()
        await self._gather([self._query(q, rnd) for q in self.pending_queries(group, secs)[:limit]])
        self.checkpoint()
