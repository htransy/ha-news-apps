"""Hợp đồng chung cho nhà cung cấp mô hình, sổ chi phí và chuẩn hóa nguồn."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import Config


class ProviderError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class BudgetExceeded(ProviderError):
    """Chạm trần chi phí hoặc token. Không thử lại."""


@dataclass
class RawSource:
    """Nguồn do công cụ web của nhà cung cấp trả về. Mã không bao giờ tự tạo URL."""

    url: str
    title: str = ""
    published_at: str = ""
    cited: list[str] = field(default_factory=list)
    text: str = ""


@dataclass
class Result:
    content: str = ""
    structured_data: dict[str, Any] = field(default_factory=dict)
    sources: list[RawSource] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    provider_request_id: str = ""


class Provider(Protocol):
    name: str
    model: str

    def research(self, spec: str, role: str, prompt: str) -> Result: ...
    def structured(self, spec: str, role: str, prompt: str, schema: dict[str, Any], name: str) -> Result: ...
    def write(self, spec: str, role: str, prompt: str) -> Result: ...


# USD/triệu token: (đầu vào, đầu ra, đọc cache, ghi cache 1 giờ). Nguồn: bảng giá Claude API, 12/2026.
# Model không có trong bảng: người dùng khai price_* trong cấu hình, nếu không chi phí hiển thị "không rõ".
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-6": (4.0, 20.0, 0.20, 8.0),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10, 4.0),
}


class Meter:
    """Cộng dồn usage của cả lần chạy, an toàn đa luồng, chặn trước khi gọi tiếp."""

    KEYS = ("requests", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "searches")

    def __init__(self, cfg: Config, initial: dict[str, int] | None = None) -> None:
        self.cfg = cfg
        self.total = {k: int((initial or {}).get(k, 0)) for k in self.KEYS}
        self._lock = threading.Lock()

    def prices(self) -> tuple[float, float, float, float] | None:
        c = self.cfg
        if c.price_input_per_mtok > 0 and c.price_output_per_mtok > 0:
            i = c.price_input_per_mtok
            return i, c.price_output_per_mtok, i, i * 2  # không giả định giảm giá cache
        return (0.0, 0.0, 0.0, 0.0) if c.provider == "mock" else PRICES.get(c.effective_model())

    def cost(self) -> float | None:
        p = self.prices()
        if p is None:
            return None
        t = self.total
        tokens = t["input_tokens"] * p[0] + t["output_tokens"] * p[1] + t["cache_read_tokens"] * p[2] + t["cache_write_tokens"] * p[3]
        search = 0.0 if self.cfg.provider == "mock" else t["searches"] * self.cfg.price_search_per_1000 / 1000
        return round(tokens / 1e6 + search, 4)

    def add(self, usage: dict[str, int]) -> None:
        with self._lock:
            for k in self.KEYS:
                self.total[k] += int(usage.get(k, 0) or 0)

    def check(self, share: float = 1.0) -> None:
        """share < 1 dành phần ngân sách còn lại cho khâu soạn và kiểm định."""
        cost = self.cost()
        if self.cfg.max_cost_usd > 0 and cost is not None and cost >= self.cfg.max_cost_usd * share:
            raise BudgetExceeded(f"Chạm trần chi phí {self.cfg.max_cost_usd * share:.2f} USD (đã dùng {cost:.2f} USD)")
        used = sum(self.total[k] for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))
        if used >= self.cfg.max_tokens_per_run * share:
            raise BudgetExceeded(f"Chạm trần token {int(self.cfg.max_tokens_per_run * share):,} (đã dùng {used:,})")


class SourceBag:
    """Gộp nguồn theo URL trong một câu trả lời."""

    def __init__(self) -> None:
        self.items: dict[str, RawSource] = {}

    def add(self, url: Any, title: Any = "", published: Any = "", cited: Any = "", text: Any = "") -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return
        s = self.items.setdefault(url, RawSource(url))
        s.title = s.title or str(title or "")[:300]
        s.published_at = s.published_at or str(published or "")[:60]
        if cited and cited not in s.cited:
            s.cited.append(str(cited)[:600])
        if text:
            s.text = (s.text + "\n" + str(text))[:200_000]


def create(cfg: Config, meter: Meter) -> Provider:
    if cfg.mode != "paid":  # khóa cuối: chế độ Miễn phí không bao giờ tạo được nhà cung cấp trả phí
        raise ProviderError("Đang ở chế độ Miễn phí, không gọi nhà cung cấp trả phí")
    if not cfg.api_key():
        raise ProviderError(f"Thiếu API key cho {cfg.provider}. Nhập ở tab Cấu hình của add-on.")
    if cfg.provider == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(cfg, meter)
    if cfg.provider == "openai":
        from .openai_provider import OpenAIProvider

        return OpenAIProvider(cfg, meter)
    from .mock_provider import MockProvider

    return MockProvider(cfg, meter)
