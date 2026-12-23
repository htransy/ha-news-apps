"""OpenAI Responses API: công cụ web_search, structured outputs."""

from __future__ import annotations

import json
from typing import Any

import openai

from ..config import Config
from .base import Meter, ProviderError, Result, SourceBag


class OpenAIProvider:
    name = "openai"

    def __init__(self, cfg: Config, meter: Meter, client: Any = None) -> None:
        self.cfg, self.meter, self.model = cfg, meter, cfg.effective_model()
        self.client = client or openai.OpenAI(api_key=cfg.openai_api_key, timeout=float(cfg.request_timeout_s), max_retries=cfg.max_retries)

    def _send(self, spec: str, role: str, prompt: str, **kw: Any) -> Any:
        self.meter.check()
        try:
            r = self.client.responses.create(
                model=self.model,
                instructions=spec + "\n\n" + role,
                input=prompt,
                store=False,
                reasoning={"effort": self.cfg.effort},
                max_output_tokens=self.cfg.max_output_tokens,
                **kw,
            )
        except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise ProviderError(f"OpenAI từ chối API key (HTTP {e.status_code})") from e
        except openai.RateLimitError as e:
            raise ProviderError("OpenAI báo quá hạn mức (429)", retryable=True) from e
        except openai.APIStatusError as e:
            raise ProviderError(f"OpenAI HTTP {e.status_code}: {e.message}", retryable=e.status_code >= 500) from e
        except openai.APIConnectionError as e:
            raise ProviderError(f"Không kết nối được OpenAI: {type(e).__name__}", retryable=True) from e
        u = r.usage
        cached = getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
        searches = sum(1 for i in r.output if i.type == "web_search_call")
        self.meter.add({"requests": 1, "input_tokens": u.input_tokens - cached, "output_tokens": u.output_tokens, "cache_read_tokens": cached, "searches": searches})
        if r.status != "completed":
            why = getattr(r.incomplete_details, "reason", None) or r.status
            raise ProviderError(f"OpenAI trả về chưa hoàn chỉnh: {why}")
        for item in r.output:
            for part in getattr(item, "content", None) or []:
                if getattr(part, "type", "") == "refusal":
                    raise ProviderError("Mô hình từ chối yêu cầu")
        return r

    def research(self, spec: str, role: str, prompt: str) -> Result:
        r = self._send(
            spec,
            role,
            prompt,
            tools=[{"type": "web_search"}],
            include=["web_search_call.action.sources"],
            max_tool_calls=self.cfg.max_searches_per_module + self.cfg.max_fetches_per_module,
        )
        bag = SourceBag()
        for item in r.output:
            if item.type == "web_search_call":
                action = getattr(item, "action", None)
                bag.add(getattr(action, "url", None))
                for s in getattr(action, "sources", None) or []:
                    bag.add(getattr(s, "url", None))
            elif item.type == "message":
                for part in item.content:
                    for a in getattr(part, "annotations", None) or []:
                        if a.type == "url_citation":
                            # Đoạn này do mô hình viết, không phải trích từ trang, nên không dùng làm bằng chứng.
                            bag.add(a.url, a.title)
        return Result(r.output_text, {}, list(bag.items.values()), {}, r.id)

    def structured(self, spec: str, role: str, prompt: str, schema: dict[str, Any], name: str) -> Result:
        r = self._send(spec, role, prompt, text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}})
        try:
            return Result("", json.loads(r.output_text), [], {}, r.id)
        except json.JSONDecodeError as e:
            raise ProviderError(f"Structured output hỏng ({name}): {e}", retryable=True) from e

    def write(self, spec: str, role: str, prompt: str) -> Result:
        r = self._send(spec, role, prompt)
        return Result(r.output_text, {}, [], {}, r.id)
