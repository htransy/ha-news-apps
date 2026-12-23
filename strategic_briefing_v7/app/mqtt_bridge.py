"""Cầu nối MQTT: nhận lệnh, công bố trạng thái và MQTT Discovery."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from . import __version__
from .modes import LABELS, ModeSwitch
from .storage import Storage, max_score
from .util import dumps, to_local
from .web.server import duration

log = logging.getLogger("mqtt")
ROOT = "strategic_briefing_v7"
UID = "strategic_briefing_v7"
DISCOVERY = f"homeassistant/device/{UID}/config"


def discovery() -> dict[str, Any]:
    def ent(platform: str, key: str, name: str, topic: str, tpl: str, **kw: Any) -> dict[str, Any]:
        return {
            "p": platform,
            "unique_id": f"{UID}_{key}",
            "default_entity_id": f"{platform}.{UID}_{key}",
            "name": name,
            "state_topic": f"{ROOT}/{topic}",
            "value_template": tpl,
            **kw,
        }

    s, b = "sensor", "binary_sensor"
    none = "{{ value_json.%s if value_json.%s is not none else 'unknown' }}"
    return {
        "dev": {"ids": [UID], "name": "Bản tin chiến lược V7", "mf": "Local", "mdl": "Strategic Briefing", "sw": __version__},
        "o": {"name": UID, "sw": __version__},
        "availability_topic": f"{ROOT}/availability",
        "qos": 1,
        "cmps": {
            "status": ent(s, "status", "Trạng thái", "status", "{{ value_json.status }}", icon="mdi:newspaper-variant-outline", json_attributes_topic=f"{ROOT}/status"),
            "progress": ent(
                s, "progress", "Tiến độ", "progress", "{{ value_json.progress }}", unit_of_measurement="%", icon="mdi:progress-clock", json_attributes_topic=f"{ROOT}/progress"
            ),
            "latest_report_date": ent(s, "latest_report_date", "Ngày bản tin gần nhất", "latest", none % (("report_date",) * 2), icon="mdi:calendar"),
            "latest_success_date": ent(s, "latest_success_date", "Ngày bản tin ĐẠT gần nhất", "latest", none % (("success_date",) * 2), icon="mdi:calendar-check"),
            "quality_score": ent(s, "quality_score", "Điểm chất lượng", "latest", none % (("score",) * 2), icon="mdi:star-check"),
            "last_duration": ent(s, "last_duration", "Thời lượng lần chạy", "status", none % (("duration_s",) * 2), unit_of_measurement="s", device_class="duration"),
            "last_error": ent(s, "last_error", "Lỗi gần nhất", "error", "{{ value_json.error }}", icon="mdi:alert-circle-outline"),
            "passed": ent(b, "passed", "Lần chạy gần nhất ĐẠT", "status", "{{ 'ON' if value_json.passed else 'OFF' }}", icon="mdi:check-decagram"),
            "running": ent(b, "running", "Đang chạy", "status", "{{ 'ON' if value_json.running else 'OFF' }}", device_class="running"),
            "mode": ent("select", "mode", "Chế độ", "mode", "{{ value }}", command_topic=f"{ROOT}/mode/set", options=list(LABELS.values()), icon="mdi:cash-sync"),
        },
    }


class MqttBridge:
    def __init__(self, storage: Storage, submit: Callable[[dict[str, Any]], dict[str, Any]], client: Any = None, modes: ModeSwitch | None = None) -> None:
        self.db, self.submit, self.modes = storage, submit, modes
        self.connected = threading.Event()
        # Phiên bền: lệnh QoS 1 gửi lúc add-on tắt ngắn sẽ được broker giữ; lệnh quá cũ bị job_manager từ chối theo ts.
        self.client = client or mqtt.Client(CallbackAPIVersion.VERSION2, client_id=UID, protocol=mqtt.MQTTv5)
        self.client.on_connect, self.client.on_message = self._on_connect, self._on_message
        self.client.on_disconnect = lambda *a: self.connected.clear()
        self.client.will_set(f"{ROOT}/availability", "offline", qos=1, retain=True)

    def start(self, host: str, port: int, user: str, password: str) -> None:
        if user:
            self.client.username_pw_set(user, password)
        props = Properties(PacketTypes.CONNECT)
        props.SessionExpiryInterval = 6 * 3600
        self.client.connect_async(host, port, keepalive=60, clean_start=False, properties=props)
        self.client.loop_start()

    def stop(self) -> None:
        self._pub("availability", "offline")
        time.sleep(0.3)
        self.client.disconnect()
        self.client.loop_stop()

    def _pub(self, topic: str, payload: Any, retain: bool = True) -> None:
        self.client.publish(f"{ROOT}/{topic}", payload if isinstance(payload, str) else dumps(payload), qos=1, retain=retain)

    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason: Any, props: Any = None) -> None:
        if reason.is_failure:
            log.error("MQTT từ chối kết nối: %s", reason)
            return
        client.subscribe(f"{ROOT}/command", qos=1)
        client.subscribe(f"{ROOT}/mode/set", qos=1)
        client.publish(DISCOVERY, dumps(discovery()), qos=1, retain=True)
        self._pub("availability", "online")
        self.connected.set()
        self.publish_state()

    def _on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        if msg.retain:
            log.warning("Bỏ qua lệnh retained để tránh chạy lại ngoài ý muốn")
            return
        if msg.topic == f"{ROOT}/mode/set":
            self._set_mode(msg.payload)
            return
        try:
            if len(msg.payload) > 4096:
                raise ValueError("quá dài")
            cmd = json.loads(msg.payload)
            if not isinstance(cmd, dict):
                raise ValueError("không phải đối tượng JSON")
        except (ValueError, UnicodeDecodeError) as e:
            log.warning("Lệnh MQTT hỏng: %s", e)
            return
        res = self.submit(cmd)
        if not res["accepted"]:
            self._pub("event", {"type": "rejected", "code": res["code"], "message": res["message"], "reason": str(cmd.get("reason", ""))[:40]}, retain=False)

    def _set_mode(self, payload: bytes) -> None:
        try:
            if not self.modes:
                raise ValueError("Không đổi được chế độ")
            self.modes.set({v: k for k, v in LABELS.items()}.get(payload.decode("utf-8", "replace"), ""))
        except ValueError as e:
            log.warning("Từ chối đổi chế độ: %s", e)
            self._pub("event", {"type": "rejected", "code": "mode", "message": str(e), "reason": "mode"}, retain=False)
        self.publish_state()  # bị từ chối thì nút trên Home Assistant quay về giá trị thật

    def publish_state(self) -> None:
        if not self.connected.is_set():
            return
        if self.modes:
            self._pub("mode", LABELS[self.modes.cfg.mode])
        run = self.db.latest_attempt() or {}
        rep, ok = self.db.latest_report(), self.db.latest_success()
        status = run.get("status", "idle")
        self._pub(
            "status",
            {
                "status": status,
                "outcome": run.get("outcome"),
                "run_id": run.get("run_id"),
                "report_date": run.get("report_date"),
                "reason": run.get("reason"),
                "provider": run.get("provider"),
                "score": run.get("score"),
                "max_score": max_score(run),
                "model": run.get("model"),
                "rounds": run.get("rounds", 0),
                "started_at": to_local(run.get("started_at")),
                "duration_s": duration(run) if run.get("finished_at") else None,
                "cost_usd": run.get("cost_usd"),
                "spec_sha256": (run.get("spec_sha256") or "")[:16],
                "passed": status == "passed",
                "running": status not in ("idle", "passed", "failed", "aborted"),
            },
        )
        self._pub("progress", {"progress": run.get("progress", 0), "stage": status, "detail": (run.get("detail") or "")[:200]})
        self._pub(
            "latest",
            {
                "report_date": rep["report_date"] if rep else None,
                "outcome": rep["outcome"] if rep else None,
                "score": rep["score"] if rep else None,
                "max_score": max_score(rep) if rep else None,
                "revision": rep["revision"] if rep else None,
                "success_date": ok["report_date"] if ok else None,
            },
        )
        self._pub("error", {"error": (run.get("error") or "Không")[:240]})

    def finished(self, run: dict[str, Any]) -> None:
        """Sự kiện một lần, không retained, để automation thông báo không lặp khi HA khởi động lại."""
        self._pub(
            "event",
            {
                "type": "finished",
                "status": run.get("status"),
                "outcome": run.get("outcome"),
                "score": run.get("score"),
                "max_score": max_score(run),
                "report_date": run.get("report_date"),
                "error": (run.get("error") or "")[:500],
            },
            retain=False,
        )
