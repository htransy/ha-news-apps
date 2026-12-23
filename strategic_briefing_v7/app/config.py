"""Cấu hình: /data/options.json (Supervisor) + phần không nhạy cảm chỉnh trên dashboard."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .util import REDACTOR

MODES = ("free", "paid")
PROVIDERS = ("anthropic", "openai", "mock")
EFFORTS = ("low", "medium", "high")
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-6", "openai": "gpt-6.3-astra", "mock": "mock-1"}
SECRET_FIELDS = ("anthropic_api_key", "openai_api_key", "mqtt_password")

AI_ENTITY = re.compile(r"(ai_task\.\w{1,100})?")

# Khóa được chỉnh trên dashboard: (kiểu, nhỏ nhất, lớn nhất) hoặc danh sách lựa chọn.
EDITABLE: dict[str, Any] = {
    "free_ai_entity": AI_ENTITY,
    "free_ai_fallback": AI_ENTITY,
    "provider": ("anthropic", "openai"),
    "model": str,
    "effort": EFFORTS,
    "max_repair_rounds": (int, 0, 3),
    "request_timeout_s": (int, 60, 3600),
    "max_cost_usd": (float, 0.0, 200.0),
    "retention_days": (int, 0, 3650),
}


@dataclass
class Config:
    mode: str = "free"
    free_ai_entity: str = ""  # thực thể ai_task của Home Assistant, để trống là không dùng AI
    free_ai_fallback: str = ""
    provider: str = "anthropic"
    model: str = ""
    effort: str = "medium"
    anthropic_api_key: str = field(default="", repr=False)
    openai_api_key: str = field(default="", repr=False)
    timezone: str = "Asia/Bangkok"
    max_repair_rounds: int = 3
    max_requests_per_module: int = 6
    max_searches_per_module: int = 8
    max_fetches_per_module: int = 6
    max_fetch_tokens: int = 12000
    max_output_tokens: int = 32000
    max_tokens_per_run: int = 6_000_000
    max_sources: int = 300
    max_source_bytes: int = 2_000_000
    request_timeout_s: int = 900
    max_retries: int = 2
    job_retries: int = 1
    max_cost_usd: float = 8.0
    price_input_per_mtok: float = 0.0
    price_output_per_mtok: float = 0.0
    price_search_per_1000: float = 10.0
    research_concurrency: int = 2
    retention_days: int = 0
    market_holidays: list[str] = field(default_factory=list)
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = field(default="", repr=False)
    log_level: str = "INFO"
    data_dir: Path = Path("/data")
    spec_path: Path = Path("/config/strategic_briefing_v7/handoff.md")
    seed_spec_path: Path = Path("/app/spec/handoff.md")

    def effective_model(self) -> str:
        return self.model.strip() or DEFAULT_MODELS[self.provider]

    def api_key(self, provider: str = "") -> str:
        return {"anthropic": self.anthropic_api_key, "openai": self.openai_api_key, "mock": "mock"}[provider or self.provider]

    def public(self) -> dict[str, Any]:
        """Bản an toàn để hiển thị: bí mật chỉ còn trạng thái đã đặt hay chưa."""
        out: dict[str, Any] = {}
        for f in fields(self):
            v = getattr(self, f.name)
            out[f.name] = bool(v) if f.name in SECRET_FIELDS else (str(v) if isinstance(v, Path) else v)
        out["model"] = self.effective_model()
        return out


def load(options_path: Path | None = None, **overrides: Any) -> Config:
    path = options_path or Path(os.environ.get("SBV7_OPTIONS", "/data/options.json"))
    raw: dict[str, Any] = json.loads(path.read_text("utf-8")) if path.exists() else {}
    known = {f.name for f in fields(Config)}
    values = {k: v for k, v in raw.items() if k in known and v is not None}
    values.update(overrides)
    for k in ("data_dir", "spec_path", "seed_spec_path"):
        if k in values:
            values[k] = Path(values[k])
    cfg = Config(**values)
    if cfg.provider not in PROVIDERS:
        raise ValueError(f"provider không hợp lệ: {cfg.provider}")
    if cfg.mode not in MODES:
        raise ValueError(f"mode không hợp lệ: {cfg.mode}")
    cfg.max_repair_rounds = max(0, min(3, int(cfg.max_repair_rounds)))
    REDACTOR.add(*(getattr(cfg, k) for k in SECRET_FIELDS))
    return cfg


def validate_edit(key: str, value: Any) -> Any:
    """Kiểm tra một thay đổi từ dashboard. Khóa ngoài danh sách bị từ chối."""
    rule = EDITABLE.get(key)
    if rule is None:
        raise ValueError(f"không được chỉnh khóa này: {key}")
    if isinstance(rule, re.Pattern):
        value = str(value).strip()
        if not rule.fullmatch(value):
            raise ValueError("chỉ nhận thực thể ai_task của Home Assistant")
        return value
    if rule is str:
        value = str(value).strip()
        if len(value) > 80 or any(c.isspace() for c in value):
            raise ValueError("tên model không hợp lệ")
        return value
    if isinstance(rule[0], str):
        if value not in rule:
            raise ValueError(f"giá trị không hợp lệ cho {key}")
        return value
    kind, lo, hi = rule
    value = kind(value)
    if not lo <= value <= hi:
        raise ValueError(f"{key} phải trong khoảng {lo} đến {hi}")
    return value


def apply_edits(cfg: Config, edits: dict[str, Any]) -> None:
    if edits.get("mode") in MODES:
        cfg.mode = edits["mode"]
    for k, v in edits.items():
        if k in EDITABLE:
            setattr(cfg, k, validate_edit(k, v))
