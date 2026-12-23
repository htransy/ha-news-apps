"""Bộ chuyển đổi mô hình AI: Anthropic (SDK chính thức), OpenAI Responses, Google Gemini.

Tên mô hình luôn lấy từ cấu hình, không ghi cứng trong mã.
"""

from __future__ import annotations

import json
from typing import Any

from .base import LLMProvider, ProviderError
from .http import HttpClient
from .resilience import CircuitBreaker, with_retry

LLM_TIMEOUT = 300.0
MAX_OUTPUT_TOKENS = 16000
# Các dòng mô hình có bộ lọc an toàn và hỗ trợ tự chuyển mô hình khi bị từ chối (tin y sinh dễ gặp).
_FALLBACK_MODELS = ("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5")


_TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
          "boolean": bool}


def conforms(data: Any, schema: dict[str, Any]) -> bool:
    """Kiểm tra phần lược đồ mà add-on dùng: kiểu, trường bắt buộc, enum."""
    kind = schema.get("type")
    if kind and (not isinstance(data, _TYPES[kind])
                 or (kind in ("integer", "number") and isinstance(data, bool))):
        return False
    if "enum" in schema and data not in schema["enum"]:
        return False
    if kind == "object":
        return all(k in data for k in schema.get("required", [])) and all(
            conforms(data[k], s) for k, s in schema.get("properties", {}).items() if k in data)
    return kind != "array" or all(conforms(x, schema.get("items", {})) for x in data)


def _parse(text: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Không tin lời hứa "đúng lược đồ" của dịch vụ: sai dạng thì coi là lỗi, có thể thử lại."""
    try:
        data = json.loads(text)
    except ValueError as err:
        raise ProviderError("LLM_BAD_JSON", retryable=True) from err
    if not conforms(data, schema):
        raise ProviderError("LLM_BAD_JSON", "sai lược đồ", retryable=True)
    return data


class AnthropicLLM(LLMProvider):
    name = "anthropic"

    def __init__(self, key: str, model: str, retries: int, client: Any = None):
        import anthropic

        self._sdk = anthropic
        self.model, self.breaker = model, CircuitBreaker()
        # SDK tự retry 429/5xx/mất kết nối theo retry-after.
        self.client = client or anthropic.AsyncAnthropic(
            api_key=key, max_retries=retries, timeout=LLM_TIMEOUT)

    async def close(self) -> None:
        await self.client.close()

    async def complete_json(self, *, purpose: str, system: str, user: str,
                            schema: dict[str, Any], context: Any = None) -> dict[str, Any]:
        return await with_retry(lambda: self._call(system, user, schema), retries=1,
                                breaker=self.breaker)

    async def _call(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        sdk = self._sdk
        request: dict[str, Any] = {
            "model": self.model, "max_tokens": MAX_OUTPUT_TOKENS, "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        try:
            if self.model.startswith(_FALLBACK_MODELS):
                resp = await self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)
            else:
                resp = await self.client.messages.create(**request)
        except sdk.AuthenticationError as err:
            raise ProviderError("AUTH_OR_FORBIDDEN", "khóa Anthropic không hợp lệ") from err
        except sdk.NotFoundError as err:
            raise ProviderError("MODEL_NOT_FOUND", self.model) from err
        except sdk.RateLimitError as err:
            raise ProviderError("RATE_LIMITED") from err
        except sdk.APIStatusError as err:
            raise ProviderError(f"HTTP_{err.status_code}") from err
        except sdk.APIConnectionError as err:
            raise ProviderError("NETWORK", type(err).__name__) from err
        if resp.stop_reason != "end_turn":
            raise ProviderError(f"LLM_STOP_{str(resp.stop_reason).upper()}",
                                retryable=resp.stop_reason == "schema_enforcement_failed")
        text = next((b.text for b in reversed(resp.content) if b.type == "text"), "")
        return _parse(text, schema)


class OpenAILLM(LLMProvider):
    name = "openai"
    URL = "https://api.openai.com/v1/responses"

    def __init__(self, client: HttpClient, key: str, model: str):
        self.client, self._key, self.model = client, key, model
        self.breaker = CircuitBreaker()

    async def complete_json(self, *, purpose: str, system: str, user: str,
                            schema: dict[str, Any], context: Any = None) -> dict[str, Any]:
        return await with_retry(lambda: self._call(purpose, system, user, schema),
                                retries=self.client.retries, breaker=self.breaker)

    async def _call(self, purpose: str, system: str, user: str,
                    schema: dict[str, Any]) -> dict[str, Any]:
        data = await self.client.json(
            "POST", self.URL, timeout=LLM_TIMEOUT,
            headers={"Authorization": f"Bearer {self._key}"},
            json={"model": self.model, "store": False, "max_output_tokens": MAX_OUTPUT_TOKENS,
                  "input": [{"role": "system", "content": system},
                            {"role": "user", "content": user}],
                  "text": {"format": {"type": "json_schema", "name": purpose, "strict": True,
                                      "schema": schema}}})
        if data.get("status") != "completed":
            reason = (data.get("incomplete_details") or {}).get("reason", data.get("status"))
            raise ProviderError(f"LLM_STOP_{str(reason).upper()}")
        parts = [c for item in data.get("output", []) if item.get("type") == "message"
                 for c in item.get("content", [])]
        if any(c.get("type") == "refusal" for c in parts):
            raise ProviderError("LLM_STOP_REFUSAL")
        return _parse("".join(c.get("text", "") for c in parts
                              if c.get("type") == "output_text"), schema)


class GeminiLLM(LLMProvider):
    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

    def __init__(self, client: HttpClient, key: str, model: str):
        self.client, self._key, self.model = client, key, model.removeprefix("models/")
        self.breaker = CircuitBreaker()

    async def complete_json(self, *, purpose: str, system: str, user: str,
                            schema: dict[str, Any], context: Any = None) -> dict[str, Any]:
        return await with_retry(lambda: self._call(system, user, schema),
                                retries=self.client.retries, breaker=self.breaker)

    async def _call(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        data = await self.client.json(
            "POST", self.URL.format(self.model), timeout=LLM_TIMEOUT,
            headers={"x-goog-api-key": self._key},
            json={"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": user}]}],
                  "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS,
                                       "responseMimeType": "application/json",
                                       "responseJsonSchema": schema}})
        cands = data.get("candidates") or []
        if not cands:
            raise ProviderError("LLM_STOP_BLOCKED")
        if (reason := cands[0].get("finishReason")) != "STOP":
            raise ProviderError(f"LLM_STOP_{reason}")
        parts = (cands[0].get("content") or {}).get("parts", [])
        return _parse("".join(p.get("text", "") for p in parts if not p.get("thought")), schema)
