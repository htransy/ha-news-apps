"""Provider giả lập cho chế độ dry_run và kiểm thử. Không gọi mạng.

Mọi URL dùng tên miền .example (dành riêng cho ví dụ) để không thể nhầm với nguồn thật.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

from ..research.catalog import FEEDS, QUERIES, SCIENCE_SECTIONS, SECTIONS
from ..research.prompts import CRITERIA
from .base import (
    Fetched,
    Hit,
    LLMProvider,
    PaperMetadataProvider,
    ProviderError,
    Providers,
    SearchProvider,
    SourceFetcher,
)

_THEMES = {9: "HOME_ASSISTANT", 5: "AI_LAP_TRINH", 10: "THIET_BI_DEO", 12: "CAMERA_PICKLEBALL"}


def _section_of(query: str) -> tuple[str, int, int]:
    for i, q in enumerate(QUERIES):
        if query.startswith(q.text.replace("{my}", "").rstrip()):
            return q.group, q.section, i
    raise ProviderError("MOCK_UNKNOWN_QUERY", query)


class MockWorld:
    """Dữ liệu cố định và các núm chỉnh để tái hiện từng tình huống lỗi."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)
        self.queries: list[str] = []
        self.llm_calls: list[str] = []
        self.pages: dict[str, str] = {}
        # Hàm (nhóm, mục, truy vấn) -> số kết quả; mặc định 3.
        self.hit_count: Callable[[str, int, str], int] = lambda g, s, q: 3
        self.search_error: Callable[[str], ProviderError | None] = lambda q: None
        self.llm_error: Callable[[str, int], ProviderError | None] = lambda purpose, n: None
        # Hàm sửa kết quả AI trước khi trả về, theo mục đích gọi.
        self.feeds = False  # True: RSS giả lập có tin (chế độ Miễn phí)
        self.hooks: dict[str, Callable[[dict[str, Any], Any], dict[str, Any]]] = {}

    def hits(self, query: str, api: bool) -> list[Hit]:
        self.queries.append(query)
        if err := self.search_error(query):
            raise err
        group, section, idx = _section_of(query)
        out = []
        for k in range(self.hit_count(group, section, query)):
            url = f"https://fixture.example/{group.lower()}/{section}/{idx}-{k}"
            text = self.text(section, idx, k)
            published = (self.now - timedelta(hours=5 + k)).isoformat(timespec="seconds")
            title = f"Fixture {SECTIONS[section]} {idx}-{k}"
            self.pages[url] = (
                f"<html><head><title>{title}</title><meta property='article:published_time' "
                f"content='{published}'></head><body><article><p>{text}</p></article></body></html>")
            science = section in SCIENCE_SECTIONS
            out.append(Hit(url, title, text, published, "Fixture Lab",
                           "PEER_REVIEWED" if science else "OFFICIAL", api))
        return out

    @staticmethod
    def text(section: int, idx: int, k: int) -> str:
        n, x = 100 + idx * 7 + k, 11 + (idx * 3 + k) % 70
        return (f"Fixture entity F{section}-{idx}-{k} was released and is generally available. "
                f"In a controlled test with {n} samples the method improved the main outcome by "
                f"{x}% compared with the control group. The study was limited to one laboratory "
                "and a short follow-up period. " + "Additional context sentence. " * 16)


class MockSearch(SearchProvider):
    name = "mock-search"

    def __init__(self, world: MockWorld):
        self.world = world

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        return self.world.hits(query, False)


class MockPapers(PaperMetadataProvider):
    name = "mock-papers"

    def __init__(self, world: MockWorld):
        self.world = world

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        return self.world.hits(query, True)


class MockFetcher(SourceFetcher):
    def __init__(self, world: MockWorld):
        self.world = world

    async def fetch(self, url: str, *, feed: bool = False) -> Fetched:
        if feed and self.world.feeds:
            return Fetched(url, 200, "application/rss+xml", self._rss(url))
        if feed:
            return Fetched(url, 200, "application/rss+xml", "<rss><channel></channel></rss>")
        if url not in self.world.pages:
            raise ProviderError("HTTP_404")
        return Fetched(url, 200, "text/html", self.world.pages[url])


    def _rss(self, url: str) -> str:
        n = [f.url for f in FEEDS].index(url)
        items = []
        for k, word in enumerate(("robotics", "quantum", "battery")):
            link = f"https://fixture.example/feed/{n}/{k}"
            title = f"{word.title()} fixture story from {FEEDS[n].publisher}"
            when = (self.world.now - timedelta(hours=3 + k)).isoformat(timespec="seconds")
            body = MockWorld.text(FEEDS[n].sections[0], n, k)
            self.world.pages[link] = (
                f"<html><head><title>{title}</title><meta property='article:published_time' "
                f"content='{when}'></head><body><article><p>{body}</p></article></body></html>")
            items.append(f"<item><title>{escape(title)}</title><link>{link}</link><pubDate>{when}</pubDate>"
                         f"<description>{escape(body)}</description></item>")
        return f"<rss><channel>{''.join(items)}</channel></rss>"


class MockFreeAI:
    """Đóng vai AI Task của Home Assistant: đọc mã nguồn trong lời nhắc, trả JSON hợp lệ."""

    def __init__(self) -> None:
        self.prompts: list[tuple[str, str, str]] = []
        self.error: Callable[[str, int], ProviderError | None] = lambda entity, n: None
        self.reply: Callable[[str, str], str] | None = None

    async def entities(self) -> list[tuple[str, str]]:
        return [("ai_task.gia_lap", "AI giả lập"), ("ai_task.du_phong", "AI dự phòng giả lập")]

    async def ask(self, entity: str, task: str, text: str) -> str:
        self.prompts.append((entity, task, text))
        if err := self.error(entity, len(self.prompts)):
            raise err
        if self.reply:
            return self.reply(task, text)
        refs = re.findall(r"^\[(E\d+)\]", text, re.M)
        if '"diem_chinh"' in text:
            return json.dumps({
                "diem_chinh": [{"y": "Điểm chính giả lập để kiểm tra quy trình.", "nguon": [r]}
                               for r in refs[:5]],
                "nhan_dinh": [{"y": "Nhận định giả lập được rút ra từ hai tin khác nhau.",
                               "nguon": refs[i:i + 2]} for i in range(2)]}, ensure_ascii=False)
        return "```json\n" + json.dumps({r: {
            "tieu_de": "Tin giả lập dùng để kiểm tra quy trình",
            "tom_tat": "Đây là nội dung giả lập, không phải tin thật."} for r in refs},
            ensure_ascii=False) + "\n```"


class MockLLM(LLMProvider):
    name, model = "mock", "mock-model"

    def __init__(self, world: MockWorld):
        self.world = world

    async def complete_json(self, *, purpose: str, system: str, user: str,
                            schema: dict[str, Any], context: Any = None) -> dict[str, Any]:
        self.world.llm_calls.append(purpose)
        if err := self.world.llm_error(purpose, self.world.llm_calls.count(purpose)):
            raise err
        data = getattr(self, f"_{purpose}")(context)
        hook = self.world.hooks.get(purpose)
        return hook(data, context) if hook else data

    @staticmethod
    def _extract(ctx: Any) -> dict[str, Any]:
        items, rejected = [], []
        for s in ctx["sources"]:
            m = re.search(r"entity (F(\d+)-\S+) was .*?In a controlled test with (\d+) samples "
                          r"the method improved the main outcome by (\d+)%", s["text"], re.S)
            if not m:
                rejected.append({"source_key": s["key"], "reason": "Không có dữ kiện mới"})
                continue
            entity, section, n, x = m[1], int(m[2]), m[3], m[4]
            science = section in SCIENCE_SECTIONS
            items.append({
                "source_key": s["key"], "section_id": section, "entity": f"Mẫu {entity}",
                "kind": "research" if science else "robot" if section == 7 else "software",
                "claim": f"Dữ liệu giả lập {entity} cải thiện kết quả chính {x}% so với đối chứng.",
                "quote": f"the method improved the main outcome by {x}% compared with the control",
                "quantitative": [{"label": "Mức cải thiện", "value": x, "unit": "%"}],
                "method": "Thử nghiệm có đối chứng", "sample_size": f"{n} mẫu",
                "control": "Nhóm đối chứng", "limitations": "Chỉ một phòng thí nghiệm",
                "novelty": "Phương pháp mới trong dữ liệu giả lập",
                "reproducibility": "SINGLE_STUDY",
                "application": "Minh họa khả năng ứng dụng của hệ thống",
                "release_state": "RESEARCH" if science else "STABLE", "event_date": "",
                "specs": f"Cải thiện {x}%", "comparison": "Tốt hơn nhóm đối chứng",
                "independent_test": "", "price": "", "product_class": "CAI_TIEN",
                "upgrade_advice": "NEN_CHO", "importance": 4})
        return {"evidence": items, "rejected": rejected}

    @staticmethod
    def _draft_sections(ctx: Any) -> dict[str, Any]:
        return {"sections": [{"section_id": s, "blocks": [
            {"text": f"Trong mục này, {rows[0]['claim'][0].lower()}{rows[0]['claim'][1:]} "
                     "Kết quả còn giới hạn ở một phòng thí nghiệm.",
             "evidence_ids": [rows[0]["ref"]]}]} for s, rows in ctx["sections"].items()]}

    @staticmethod
    def _synthesis(ctx: Any) -> dict[str, Any]:
        ev = ctx["evidence"]
        by_section: dict[int, dict[str, Any]] = {}
        for e in ev:
            by_section.setdefault(e["section_id"], e)
        first = list(by_section.values())
        science = [e for e in first if e["kind"] == "research"] or first
        return {
            "thesis": {"text": "Dữ liệu giả lập cho thấy toàn bộ quy trình nghiên cứu và kiểm "
                               "định đã chạy đủ các bước.", "evidence_ids": [ev[0]["ref"]]},
            "summary": [{"text": e["claim"], "evidence_ids": [e["ref"]]} for e in first[:6]],
            "deep": [{"title": f"Chủ đề giả lập về {e['entity_name']}",
                      "context": "Câu hỏi kỹ thuật được đặt ra trong dữ liệu giả lập",
                      "method": e["method_summary"], "quantitative": e["claim"],
                      "novelty": e["novelty"], "comparison": "So với nhóm đối chứng",
                      "limitations": e["limitations"],
                      "reproducibility": "Chưa có tái lập độc lập",
                      "application": e["application_value"], "evidence_ids": [e["ref"]]}
                     for e in science[:3]],
            "trends": [{"text": "Xu hướng giả lập được rút ra từ hai bằng chứng khác nhau.",
                        "evidence_ids": [first[i]["ref"], first[(i + 1) % len(first)]["ref"]]}
                       for i in range(min(3, len(first)))],
            "recommendations": [{"text": "Khuyến nghị giả lập: nên chờ thêm kiểm nghiệm độc lập.",
                                 "action": "NEN_CHO", "theme": _THEMES.get(e["section_id"], "KHAC"),
                                 "evidence_ids": [e["ref"]]}
                                for e in sorted(first, key=lambda e: e["section_id"]
                                                not in _THEMES)[:4]]}

    @staticmethod
    def _critic(ctx: Any) -> dict[str, Any]:
        return {"issues": [], "deductions": dict.fromkeys(CRITERIA, 0), "deduction_reason": ""}


def mock_providers(world: MockWorld | None = None, *, search: bool = True) -> Providers:
    w = world or MockWorld()
    llm = MockLLM(w)
    papers = MockPapers(w)
    return Providers(search=MockSearch(w) if search else None, fetcher=MockFetcher(w),
                     papers=dict.fromkeys(("europepmc", "arxiv", "crossref"), papers),
                     llm=llm, critic=llm, critic_same_model=True)


def mock_free_providers(world: MockWorld | None = None) -> Providers:
    w = world or MockWorld()
    w.feeds = True
    out = mock_providers(w, search=False)
    out.llm = out.critic = None
    return out
