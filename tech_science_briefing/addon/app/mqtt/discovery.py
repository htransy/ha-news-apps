"""Nội dung MQTT Discovery và trạng thái. Hàm thuần để kiểm thử không cần broker."""

from __future__ import annotations

import os
import re
from typing import Any

from ..state_machine import ALL_STATUSES
from ..version import SOFTWARE_VERSION

NS = "tech_science_briefing"
STATE, AVAILABILITY = f"{NS}/state", f"{NS}/availability"
COVERAGE, HISTORY = f"{NS}/coverage", f"{NS}/history"
ENABLED_STATE, ENABLED_SET = f"{NS}/enabled/state", f"{NS}/enabled/set"
SCHEDULE_SET = f"{NS}/schedule/set"
MODE_SET = f"{NS}/mode/set"
MODE_NAMES = {"free": "Miễn phí", "paid": "Có phí"}
CMD = {k: f"{NS}/cmd/{k}" for k in ("run", "retry", "cancel")}


def panel_path() -> str:
    """Trang Ingress của app, mở được cả khi app chưa hiện ở thanh bên.

    Tên máy chủ do Supervisor đặt theo slug, gồm cả tiền tố kho cài.
    """
    host = os.environ.get("HOSTNAME", "").lower()
    ok = re.fullmatch(r"[a-z0-9]+-tech-science-briefing", host)
    return "/app/" + (host.replace("-", "_") if ok else f"local_{NS}")


def discovery_messages(prefix: str = "homeassistant") -> dict[str, dict[str, Any]]:
    device = {"identifiers": [NS], "name": "Tech Science Briefing",
              "manufacturer": "Local add-on", "model": "Bản tin Công nghệ & Khoa học V3.0",
              "sw_version": SOFTWARE_VERSION}
    out: dict[str, dict[str, Any]] = {}

    def add(component: str, key: str, name: str, icon: str, **extra: Any) -> None:
        uid = f"{NS}_{key}"
        out[f"{prefix}/{component}/{uid}/config"] = {
            "name": name, "unique_id": uid, "default_entity_id": f"{component}.{uid}",
            "icon": icon, "device": device,
            "origin": {"name": "Tech Science Briefing", "sw_version": SOFTWARE_VERSION},
            "availability_topic": AVAILABILITY, **extra}

    def sensor(key: str, name: str, icon: str, field: str, **extra: Any) -> None:
        add("sensor", key, name, icon, state_topic=STATE,
            value_template="{{ value_json.%s }}" % field, **extra)

    sensor("status", "Trạng thái", "mdi:progress-check", "status", device_class="enum",
           options=ALL_STATUSES, json_attributes_topic=STATE,
           json_attributes_template="{{ {'run_id': value_json.run_id, 'started_at': "
           "value_json.started_at, 'dry_run': value_json.dry_run, 'usage': value_json.usage, "
           "'evidence': value_json.evidence, 'sources': value_json.sources, 'panel': "
           "value_json.panel, 'mode': value_json.mode, 'run_mode': value_json.run_mode, "
           "'score_max': value_json.score_max, 'checks': value_json.checks} | tojson }}")
    sensor("phase", "Giai đoạn", "mdi:state-machine", "phase", entity_category="diagnostic")
    sensor("last_run", "Lần chạy gần nhất", "mdi:clock-check-outline", "last_run",
           device_class="timestamp", json_attributes_topic=HISTORY)
    sensor("next_run", "Lần chạy tiếp theo", "mdi:clock-start", "next_run",
           device_class="timestamp")
    sensor("last_score", "Điểm gần nhất", "mdi:counter", "score", unit_of_measurement="điểm",
           state_class="measurement", suggested_display_precision=1, json_attributes_topic=STATE,
           json_attributes_template="{{ value_json.criteria | tojson }}")
    sensor("coverage", "Độ bao phủ", "mdi:chart-donut", "coverage", unit_of_measurement="%",
           json_attributes_topic=COVERAGE)
    sensor("report_date", "Ngày báo cáo", "mdi:calendar-text", "report_date",
           device_class="date")
    sensor("last_error", "Lỗi gần nhất", "mdi:alert-circle-outline", "last_error",
           entity_category="diagnostic")
    add("binary_sensor", "approved", "Đạt nghiệm thu", "mdi:check-decagram", state_topic=STATE,
        value_template="{{ 'ON' if value_json.approved else 'OFF' }}")
    for key, cmd, name, icon in (("run_now", "run", "Chạy ngay", "mdi:play"),
                                 ("retry", "retry", "Chạy lại", "mdi:replay"),
                                 ("cancel", "cancel", "Hủy an toàn", "mdi:stop-circle-outline")):
        add("button", key, name, icon, command_topic=CMD[cmd], payload_press="PRESS")
    add("switch", "enabled", "Cho phép chạy theo lịch", "mdi:calendar-sync",
        state_topic=ENABLED_STATE, command_topic=ENABLED_SET)
    add("select", "mode", "Chế độ", "mdi:tune-variant", state_topic=STATE, command_topic=MODE_SET,
        options=list(MODE_NAMES.values()), value_template="{{ value_json.mode_name }}")
    return out


def state_messages(snap: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    """Thông điệp trạng thái. Không chứa khóa, đường dẫn nội bộ hay nội dung báo cáo."""
    main = {k: snap[k] for k in ("status", "phase", "run_id", "started_at", "dry_run", "last_run",
                                 "next_run", "score", "coverage", "report_date", "last_error",
                                 "approved", "criteria", "usage", "evidence", "sources", "mode",
                                 "run_mode", "score_max", "checks")}
    main["mode_name"] = MODE_NAMES[snap["mode"]]
    main["last_error"] = main["last_error"] or "Không có"
    main["panel"] = panel_path()
    return {
        STATE: main,
        COVERAGE: {**snap["groups"],
                   **{f"muc_{k}": v for k, v in snap["sections"].items()}},
        HISTORY: {"history": [{"date": h["report_date"], "status": h["status"],
                               "score": h["score_total"], "mode": h["mode"],
                               "max": 10 if h["mode"] == "free" else 50, "dry_run": bool(h["dry_run"])}
                              for h in history]},
        ENABLED_STATE: "ON" if snap["enabled"] else "OFF",
    }
