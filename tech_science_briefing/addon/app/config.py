"""Đọc cấu hình add-on. Khóa API chỉ nằm trong bộ nhớ, không ghi ra log/DB/MQTT."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    search_provider: str = "none"
    search_api_key: str = field(default="", repr=False)
    search_fallback_provider: str = "none"
    search_fallback_api_key: str = field(default="", repr=False)
    llm_provider: str = "none"
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""
    critic_provider: str = "same"
    critic_api_key: str = field(default="", repr=False)
    critic_model: str = ""
    max_runtime_minutes: int = 60
    max_search_queries: int = 48
    max_source_fetches: int = 120
    max_llm_calls: int = 30
    max_remediation_rounds: int = 2
    max_concurrent_fetches: int = 6
    source_fetch_timeout_seconds: int = 30
    provider_retry_count: int = 3
    active_context_days: int = 15
    max_runs_per_day: int = 3
    source_cache_days: int = 3
    dry_run: bool = False
    log_level: str = "info"
    timezone: str = "Asia/Bangkok"
    free: bool = False  # chỉ do for_free() đặt, không đọc từ cấu hình
    data_dir: Path = Path("/data")

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "tsb.sqlite"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def secrets(self) -> list[str]:
        keys = (self.search_api_key, self.search_fallback_api_key,
                self.llm_api_key, self.critic_api_key)
        return [k for k in keys if k]

    def for_free(self) -> Settings:
        """Bản cấu hình cho chế độ Miễn phí: gỡ mọi khóa và nhà cung cấp trả phí."""
        return replace(self, free=True, search_provider="none", search_api_key="",
                       search_fallback_provider="none", search_fallback_api_key="",
                       llm_provider="none", llm_api_key="", llm_model="",
                       critic_provider="none", critic_api_key="", critic_model="")

    def problems(self) -> list[str]:
        """Lỗi cấu hình khiến chế độ Có phí không chạy được."""
        if self.dry_run:
            return []
        out = []
        if self.llm_provider == "none":
            out.append("Chưa chọn llm_provider: không có mô hình AI để trích xuất bằng chứng.")
        else:
            if not self.llm_api_key:
                out.append("Thiếu llm_api_key.")
            if not self.llm_model:
                out.append("Thiếu llm_model.")
        if self.search_provider != "none" and not self.search_api_key:
            out.append("Đã chọn search_provider nhưng thiếu search_api_key.")
        if self.critic_provider not in ("same", "none") and not (
                self.critic_api_key and self.critic_model):
            out.append("Đã chọn critic_provider riêng nhưng thiếu critic_api_key hoặc critic_model.")
        return out


def load_settings(options_path: Path | None = None, **overrides: object) -> Settings:
    data_dir = Path(os.environ.get("TSB_DATA_DIR", "/data"))
    path = options_path or data_dir / "options.json"
    raw: dict = {}
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
    known = {f.name for f in fields(Settings)} - {"data_dir", "timezone", "free"}
    values = {k: v for k, v in raw.items() if k in known and v is not None}
    values["data_dir"] = data_dir
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class RedactFilter(logging.Filter):
    """Che khóa bí mật trong mọi dòng log, kể cả traceback."""

    def __init__(self, secrets: list[str]):
        super().__init__()
        self._secrets = [s for s in secrets if len(s) >= 4]

    def redact(self, text: str) -> str:
        for s in self._secrets:
            text = text.replace(s, "***")
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.redact(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = self.redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def setup_logging(settings: Settings, extra_secrets: list[str] | None = None) -> RedactFilter:
    flt = RedactFilter(settings.secrets + (extra_secrets or []))
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(flt)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(settings.log_level.upper())
    return flt
