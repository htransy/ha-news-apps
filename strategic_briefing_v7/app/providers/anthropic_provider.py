"""Claude Messages API: tìm web phía máy chủ, structured outputs, streaming, cache đặc tả."""

from __future__ import annotations

import json
from typing import Any

import anthropic

from ..config import Config
from .base import Meter, ProviderError, Result, SourceBag

BETAS = ["server-side-fallback-2026-07-01"]


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, cfg: Config, meter: Meter, client: Any = None) -> None:
        self.cfg, self.meter, self.model = cfg, meter, cfg.effective_model()
        self.client = client or anthropic.Anthropic(api_key=cfg.anthropic_api_key, timeout=float(cfg.request_timeout_s), max_retries=cfg.max_retries)

    def _send(self, **kw: Any) -> Any:
        self.meter.check()
        try:
            with self.client.beta.messages.stream(model=self.model, max_tokens=self.cfg.max_output_tokens, betas=BETAS, fallbacks="default", **kw) as stream:
                msg = stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise ProviderError(f"Anthropic từ chối API key (HTTP {e.status_code})") from e
        except anthropic.RateLimitError as e:
            raise ProviderError("Anthropic báo quá hạn mức (429)", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic HTTP {e.status_code}: {e.message}", retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise ProviderError(f"Không kết nối được Anthropic: {type(e).__name__}", retryable=True) from e
        except ValueError as e:
            raise ProviderError(f"Luồng trả về JSON hỏng: {e}", retryable=True) from e
        u = msg.usage
        tool = getattr(u, "server_tool_use", None)
        self.meter.add(
            {
                "requests": 1,
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "cache_read_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
                "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
                "searches": getattr(tool, "web_search_requests", 0) or 0,
            }
        )
        return msg

    def _run(self, spec: str, role: str, prompt: str, max_requests: int, **kw: Any) -> tuple[Any, list[Any]]:
        """Trả về (thông điệp cuối, mọi khối nội dung kể cả các lượt pause_turn)."""
        system = [
            {"type": "text", "text": spec, "cache_control": {"type": "ephemeral", "ttl": "1h"}},
            {"type": "text", "text": role},
        ]
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        blocks: list[Any] = []
        for _ in range(max_requests):
            msg = self._send(system=system, messages=messages, **kw)
            blocks += msg.content
            if msg.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": msg.content})
            if getattr(msg, "container", None):
                kw["container"] = msg.container.id
        reason = msg.stop_reason
        if reason == "refusal":
            raise ProviderError("Mô hình từ chối yêu cầu")
        if reason == "pause_turn":
            raise ProviderError(f"Chưa xong sau {max_requests} lượt gọi (giới hạn mỗi mô-đun)")
        if reason == "max_tokens":
            raise ProviderError(f"Đầu ra bị cắt ở {self.cfg.max_output_tokens} token; tăng max_output_tokens")
        if reason == "schema_enforcement_failed":
            raise ProviderError("Đầu ra không khớp schema", retryable=True)
        return msg, blocks

    def _effort(self, fmt: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"effort": self.cfg.effort, **({"format": fmt} if fmt else {})}

    def research(self, spec: str, role: str, prompt: str) -> Result:
        c = self.cfg
        tools = [
            {"type": "web_search_20260318", "name": "web_search", "max_uses": c.max_searches_per_module, "user_location": {"type": "approximate", "timezone": c.timezone}},
            {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": c.max_fetches_per_module, "max_content_tokens": c.max_fetch_tokens},
        ]
        msg, blocks = self._run(spec, role, prompt, c.max_requests_per_module, tools=tools, output_config=self._effort())
        bag, text = SourceBag(), []
        for b in blocks:
            if b.type == "text":
                text.append(b.text)
                for ct in getattr(b, "citations", None) or []:
                    bag.add(getattr(ct, "url", None), getattr(ct, "title", ""), cited=getattr(ct, "cited_text", ""))
            elif b.type == "web_search_tool_result" and isinstance(b.content, list):
                for r in b.content:
                    bag.add(r.url, r.title, getattr(r, "page_age", ""))
            elif b.type == "web_fetch_tool_result" and getattr(b.content, "type", "") == "web_fetch_result":
                doc = b.content.content
                src = getattr(doc, "source", None)
                body = src.data if getattr(src, "type", "") == "text" else ""
                bag.add(b.content.url, getattr(doc, "title", ""), text=body)
        return Result("".join(text), {}, list(bag.items.values()), {}, msg._request_id or msg.id)

    def structured(self, spec: str, role: str, prompt: str, schema: dict[str, Any], name: str) -> Result:
        fmt = {"type": "json_schema", "schema": schema}
        for attempt in (1, 2):  # tài liệu: gửi lại có thể thành công khi schema không khớp
            try:
                msg, blocks = self._run(spec, role, prompt, 1, output_config=self._effort(fmt))
                texts = [b.text for b in blocks if b.type == "text"]
                return Result("", json.loads(texts[-1]), [], {}, msg._request_id or msg.id)
            except (IndexError, json.JSONDecodeError) as e:
                err: Exception = ProviderError(f"Structured output hỏng ({name}): {e}", retryable=True)
            except ProviderError as e:
                if "schema" not in str(e):
                    raise
                err = e
            if attempt == 2:
                raise err
        raise AssertionError

    def write(self, spec: str, role: str, prompt: str) -> Result:
        msg, blocks = self._run(spec, role, prompt, 1, output_config=self._effort())
        return Result("".join(b.text for b in blocks if b.type == "text"), {}, [], {}, msg._request_id or msg.id)
