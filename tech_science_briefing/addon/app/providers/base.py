"""Giao diện provider. Lớp thật và lớp giả lập cùng tuân theo các giao diện này."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class ProviderError(RuntimeError):
    """Lỗi provider có mã ngắn, không chứa khóa hay nội dung phản hồi đầy đủ."""

    def __init__(self, code: str, message: str = "", *, retryable: bool = False,
                 retry_after: float | None = None):
        super().__init__(f"{code}: {message}" if message else code)
        self.code, self.retryable, self.retry_after = code, retryable, retry_after


@dataclass
class Hit:
    """Một kết quả tìm kiếm/RSS/API trước khi mở nguồn."""

    url: str
    title: str
    snippet: str = ""
    published: str | None = None  # ISO 8601, hoặc YYYY-MM-DD
    publisher: str = ""
    source_type: str = ""  # để trống thì phân loại theo tên miền
    full_text: bool = False  # snippet là tóm tắt gốc từ API khoa học, không cần mở trang


@dataclass
class Fetched:
    url: str
    status: int
    mime: str
    text: str


class SearchProvider:
    name = "none"

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        raise NotImplementedError


class SourceFetcher:
    async def fetch(self, url: str, *, feed: bool = False) -> Fetched:
        raise NotImplementedError


class PaperMetadataProvider:
    name = "papers"

    async def search(self, query: str, *, days: int, count: int) -> list[Hit]:
        raise NotImplementedError


class LLMProvider:
    name = "none"
    model = ""

    async def complete_json(self, *, purpose: str, system: str, user: str,
                            schema: dict[str, Any], context: Any = None) -> dict[str, Any]:
        """context chỉ dành cho lớp giả lập; provider thật không gửi nó đi đâu."""
        raise NotImplementedError


class CriticProvider(LLMProvider):
    """Phản biện dùng cùng giao diện, có thể là mô hình khác hoặc cùng mô hình."""


@dataclass
class Providers:
    search: SearchProvider | None
    fetcher: SourceFetcher
    papers: dict[str, PaperMetadataProvider]
    llm: LLMProvider | None
    critic: LLMProvider | None
    critic_same_model: bool = True

    async def close(self) -> None:
        for p in (self.search, self.fetcher, self.llm, self.critic, *self.papers.values()):
            closer = getattr(p, "close", None)
            if closer:
                await closer()
