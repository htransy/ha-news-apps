"""Gọi Supervisor: lấy thông tin MQTT và đọc/ghi đúng bốn helper của bản tin."""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import aiohttp

log = logging.getLogger("ha")
BASE = "http://supervisor"


class HomeAssistant:
    def __init__(self, token: str | None = None) -> None:
        self.token = token if token is not None else os.environ.get("SUPERVISOR_TOKEN", "")

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), headers={"Authorization": f"Bearer {self.token}"}) as s,
            s.request(method, BASE + path, json=body) as r,
        ):
            r.raise_for_status()
            return await r.json()

    async def mqtt(self) -> dict[str, Any] | None:
        try:
            return (await self._call("GET", "/services/mqtt"))["data"]
        except (aiohttp.ClientError, TimeoutError, KeyError) as e:
            log.warning("Không lấy được dịch vụ MQTT từ Supervisor: %s", type(e).__name__)
            return None

    async def read(self, entities: dict[str, tuple[str, str]]) -> dict[str, str] | None:
        try:
            return {k: (await self._call("GET", f"/core/api/states/{d}.{o}"))["state"] for k, (d, o) in entities.items()}
        except (aiohttp.ClientError, TimeoutError, KeyError) as e:
            log.info("Chưa đọc được helper: %s", type(e).__name__)
            return None

    async def write(self, entities: dict[str, tuple[str, str]], values: dict[str, Any]) -> None:
        if unknown := set(values) - set(entities):
            raise ValueError(f"khóa lạ: {', '.join(unknown)}")
        try:
            for k, v in values.items():
                domain, obj = entities[k]
                eid = f"{domain}.{obj}"
                if domain == "input_datetime":
                    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?", str(v)):
                        raise ValueError("giờ không hợp lệ")
                    await self._call("POST", "/core/api/services/input_datetime/set_datetime", {"entity_id": eid, "time": v})
                else:
                    await self._call("POST", f"/core/api/services/{domain}/turn_{'on' if v is True else 'off'}", {"entity_id": eid})
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ValueError(f"Home Assistant không nhận lệnh ({type(e).__name__})") from e
