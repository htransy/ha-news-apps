"""AI miễn phí qua AI Task của Home Assistant. App không giữ khóa nào của nhà cung cấp.

Chỉ dùng đúng hai lệnh: đọc danh sách thực thể và gọi ai_task.generate_data.
"""

from __future__ import annotations

import json
import re
from typing import Any

import aiohttp

from .base import ProviderError

BASE = "http://supervisor/core/api"
ASK_SECONDS = 120  # bình thường 15 đến 30 giây; lâu hơn là AI đang treo
ENTITY = re.compile(r"ai_task\.[a-z0-9_]+")


class HomeAssistantAI:
    def __init__(self, token: str, base: str = BASE):
        self._token, self.base = token, base

    async def _call(self, method: str, path: str, body: Any = None, timeout: float = 15) -> Any:
        try:
            async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    headers={"Authorization": f"Bearer {self._token}"}) as s, s.request(
                        method, self.base + path, json=body) as r:
                if r.status != 200:
                    raise ProviderError(f"HA_HTTP_{r.status}")
                return await r.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise ProviderError("HA_UNREACHABLE", type(err).__name__) from err

    async def entities(self) -> list[tuple[str, str]]:
        """(mã thực thể, tên hiển thị) của các AI Task đang có."""
        return sorted((s["entity_id"], str(s.get("attributes", {}).get("friendly_name") or s["entity_id"]))
                      for s in await self._call("GET", "/states")
                      if ENTITY.fullmatch(s.get("entity_id", "")))

    async def ask(self, entity: str, task: str, text: str) -> str:
        if not ENTITY.fullmatch(entity):
            raise ProviderError("BAD_ENTITY")
        r = await self._call("POST", "/services/ai_task/generate_data?return_response",
                             {"task_name": task, "entity_id": entity, "instructions": text}, ASK_SECONDS)
        try:
            data = r["service_response"]["data"]
        except (KeyError, TypeError) as err:
            raise ProviderError("HA_BAD_RESPONSE") from err
        return data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
