"""Cầu nối MQTT: discovery, trạng thái retained, lệnh, tự phục hồi khi mất kết nối."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import aiohttp
import paho.mqtt.client as mqtt

from ..controller import Controller, RunRejected
from .discovery import (
    AVAILABILITY,
    CMD,
    ENABLED_SET,
    MODE_NAMES,
    MODE_SET,
    SCHEDULE_SET,
    discovery_messages,
    state_messages,
)

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class MqttConfig:
    host: str
    port: int = 1883
    username: str = ""
    password: str = field(default="", repr=False)
    ssl: bool = False


async def supervisor_mqtt() -> MqttConfig | None:
    """Lấy thông tin broker từ Supervisor, không bắt người dùng nhập mật khẩu MQTT."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s, s.get(
                "http://supervisor/services/mqtt",
                headers={"Authorization": f"Bearer {token}"}) as r:
            if r.status != 200:
                LOG.warning("Supervisor chưa có dịch vụ MQTT (HTTP %s)", r.status)
                return None
            d = (await r.json())["data"]
    except (aiohttp.ClientError, TimeoutError, KeyError, ValueError) as err:
        LOG.warning("Không đọc được dịch vụ MQTT: %s", type(err).__name__)
        return None
    return MqttConfig(d["host"], int(d["port"]), d.get("username") or "",
                      d.get("password") or "", bool(d.get("ssl")))


class MqttBridge:
    def __init__(self, controller: Controller, cfg: MqttConfig):
        self.ctl, self.cfg = controller, cfg
        self.loop: asyncio.AbstractEventLoop | None = None
        self.connected = False
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tech_science_briefing")
        if cfg.username:
            c.username_pw_set(cfg.username, cfg.password)
        if cfg.ssl:
            c.tls_set()
        c.will_set(AVAILABILITY, "offline", qos=1, retain=True)
        c.reconnect_delay_set(1, 60)
        c.on_connect, c.on_disconnect, c.on_message = (
            self._on_connect, self._on_disconnect, self._on_message)
        self.client = c

    def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.ctl.listeners.append(self.publish_state)
        self.client.connect_async(self.cfg.host, self.cfg.port, keepalive=30)
        self.client.loop_start()

    def stop(self) -> None:
        if self.connected:
            self.client.publish(AVAILABILITY, "offline", qos=1, retain=True).wait_for_publish(3)
        self.client.disconnect()
        self.client.loop_stop()

    # Các callback chạy trong luồng của paho; mọi việc đụng SQLite chuyển về vòng lặp chính.
    def _post(self, fn: Any, *args: Any) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)

    def _on_connect(self, client: mqtt.Client, _u: Any, _f: Any, reason: Any, _p: Any) -> None:
        if reason.is_failure:
            LOG.error("MQTT từ chối kết nối: %s", reason)
            return
        self.connected = True
        LOG.info("Đã kết nối MQTT")
        client.subscribe([(t, 1) for t in (*CMD.values(), ENABLED_SET, SCHEDULE_SET, MODE_SET,
                                           "homeassistant/status")])
        self._post(self.publish_all)

    def _on_disconnect(self, _c: Any, _u: Any, _f: Any, reason: Any, _p: Any) -> None:
        self.connected = False
        LOG.warning("Mất kết nối MQTT (%s), sẽ tự nối lại", reason)

    def _on_message(self, _c: Any, _u: Any, msg: mqtt.MQTTMessage) -> None:
        self._post(self.handle, msg.topic, msg.payload.decode("utf-8", "replace"), msg.retain)

    def handle(self, topic: str, payload: str, retained: bool) -> None:
        if topic == "homeassistant/status":
            if payload == "online":
                self.publish_all()
            return
        try:
            if topic == SCHEDULE_SET:
                self.ctl.set_schedule(payload.strip())
            elif retained:
                LOG.warning("Bỏ qua lệnh retained ở %s", topic)  # tránh tự chạy khi nối lại
            elif topic == ENABLED_SET and payload in ("ON", "OFF"):
                self.ctl.set_enabled(payload == "ON")
            elif topic == MODE_SET:
                self.ctl.set_mode({v: k for k, v in MODE_NAMES.items()}.get(payload, payload))
            elif topic == CMD["cancel"]:
                self.ctl.cancel()
            elif topic == CMD["retry"]:
                self.ctl.start("retry")
            elif topic == CMD["run"]:
                self.ctl.start("scheduled" if payload == "SCHEDULED" else "manual")
        except RunRejected as err:
            LOG.warning("Không chạy: %s", err)
            self.ctl.db.audit(None, "IDLE", "RUN_REJECTED", str(err))
        except ValueError:
            LOG.warning("Dữ liệu không hợp lệ ở %s", topic)

    def publish_all(self) -> None:
        for topic, body in discovery_messages().items():
            self._publish(topic, body)
        self.client.publish(AVAILABILITY, "online", qos=1, retain=True)
        self.publish_state()

    def publish_state(self) -> None:
        if not self.connected:
            return  # khi nối lại, publish_all gửi trạng thái mới nhất
        for topic, body in state_messages(self.ctl.snapshot(), self.ctl.history()).items():
            self._publish(topic, body)

    def _publish(self, topic: str, body: Any) -> None:
        text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        self.client.publish(topic, text, qos=1, retain=True)
