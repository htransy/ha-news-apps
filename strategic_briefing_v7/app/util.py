"""Tiện ích dùng chung: thời gian, ghi tệp nguyên tử, che bí mật."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

BRIEFING_TZ = "Asia/Bangkok"


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(UTC).isoformat(timespec="seconds")


def to_local(value: str | None, tz: str = BRIEFING_TZ) -> str:
    """Chuyển timestamp UTC trong DB sang giờ báo cáo để hiển thị."""
    if not value:
        return ""
    return datetime.fromisoformat(value).astimezone(ZoneInfo(tz)).strftime("%d/%m/%Y %H:%M:%S")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def dumps(obj: Any, **kw: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, **kw)


_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)((?:authorization|x-api-key|api[_-]?key|password|token)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]{4,}"),
]


class Redactor(logging.Filter):
    """Che bí mật trong mọi dòng log và mọi thông báo lỗi trước khi lưu."""

    def __init__(self) -> None:
        super().__init__()
        self.values: set[str] = set()

    def add(self, *secrets: str) -> None:
        self.values.update(s for s in secrets if s and len(s) >= 4)

    def clean(self, text: str) -> str:
        for v in sorted(self.values, key=len, reverse=True):
            text = text.replace(v, "***")
        for p in _SECRET_PATTERNS:
            text = p.sub(lambda m: (m.group(1) if m.lastindex else "") + "***", text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.clean(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = self.clean(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


REDACTOR = Redactor()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": iso(), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        if record.exc_text:
            data["exc"] = record.exc_text
        return dumps(data)


def setup_logging(log_dir: Path, level: str = "INFO") -> None:
    from logging.handlers import RotatingFileHandler

    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    for h in (
        logging.StreamHandler(),
        RotatingFileHandler(log_dir / "briefing.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"),
    ):
        h.addFilter(REDACTOR)
        h.setFormatter(JsonFormatter())
        root.addHandler(h)
    # Các thư viện HTTP ở mức DEBUG có thể ghi header, nên khóa ở WARNING.
    for name in ("httpx", "httpx2", "httpcore", "openai", "anthropic", "aiohttp.access"):
        logging.getLogger(name).setLevel(logging.WARNING)
