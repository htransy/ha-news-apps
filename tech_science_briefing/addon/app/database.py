"""SQLite: migration có phiên bản, WAL, khóa ngoại, sao lưu trước khi nâng cấp."""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class MigrationError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _statements(sql: str) -> Iterator[str]:
    """Tách từng câu lệnh (kể cả TRIGGER) để chạy trong một transaction."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""
    if re.sub(r"--.*", "", buf).strip():
        raise MigrationError("Câu lệnh SQL cuối tệp chưa kết thúc")


class Database:
    def __init__(self, path: Path, migrations_dir: Path = MIGRATIONS_DIR):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = self._connect()
        try:
            self._migrate(migrations_dir)
        except BaseException:
            self.conn.close()
            raise

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        # Với WAL, NORMAL không làm hỏng CSDL khi mất điện, và tránh ép ghi đĩa ở mỗi câu lệnh.
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    @property
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self, folder: Path) -> None:
        files = sorted(folder.glob("[0-9][0-9][0-9]_*.sql"))
        latest = int(files[-1].name[:3]) if files else 0
        current = self.schema_version
        if current > latest:
            raise MigrationError(
                f"CSDL ở phiên bản {current}, mới hơn phần mềm ({latest}). "
                "Cài lại add-on mới hơn hoặc khôi phục bản sao lưu.")
        for f in files:
            number = int(f.name[:3])
            if number <= current:
                continue
            if current > 0:
                self.backup_to(self.path.with_name(f"{self.path.name}.v{current}.bak"))
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                for stmt in _statements(f.read_text(encoding="utf-8")):
                    self.conn.execute(stmt)
                self.conn.execute(f"PRAGMA user_version = {number}")
                self.conn.execute("COMMIT")
            except (sqlite3.Error, MigrationError) as err:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise MigrationError(f"Migration {f.name} thất bại, đã hoàn tác: {err}") from err
            LOG.info("Đã áp dụng migration %s", f.name)
            current = number

    def backup_to(self, target: Path) -> None:
        """Sao lưu nhất quán bằng API backup của SQLite rồi đổi tên nguyên tử."""
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.unlink(missing_ok=True)
        dst = sqlite3.connect(tmp)
        try:
            self.conn.backup(dst)
        finally:
            dst.close()
        shutil.move(tmp, target)

    @contextmanager
    def tx(self) -> Iterator[None]:
        if self.conn.in_transaction:  # lồng nhau: dùng transaction ngoài
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def all(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, *args: Any) -> sqlite3.Row | None:
        return self.conn.execute(sql, args).fetchone()

    def value(self, sql: str, *args: Any) -> Any:
        row = self.conn.execute(sql, args).fetchone()
        return row[0] if row else None

    def run(self, sql: str, *args: Any) -> int:
        return self.conn.execute(sql, args).lastrowid or 0

    def insert(self, table: str, **values: Any) -> int:
        # Tên bảng/cột luôn là hằng trong mã, không lấy từ dữ liệu ngoài.
        cols = ", ".join(values)
        marks = ", ".join("?" * len(values))
        return self.run(f"INSERT INTO {table} ({cols}) VALUES ({marks})",  # nosec B608
                        *values.values())

    def audit(self, run_id: int | None, phase: str, event: str, message: str,
              **details: Any) -> None:
        self.insert("audit_log", run_id=run_id, timestamp=utcnow(), phase=phase,
                    event_type=event, message=message,
                    details_json=json.dumps(details, ensure_ascii=False, default=str))

    def save_artifact(self, run_id: int, name: str, content: Any) -> None:
        self.run("INSERT INTO artifacts VALUES (?,?,?,?) ON CONFLICT(run_id, name) DO UPDATE "
                 "SET content_json=excluded.content_json, updated_at=excluded.updated_at",
                 run_id, name, json.dumps(content, ensure_ascii=False), utcnow())

    def load_artifact(self, run_id: int, name: str) -> Any:
        raw = self.value("SELECT content_json FROM artifacts WHERE run_id=? AND name=?",
                         run_id, name)
        return json.loads(raw) if raw else None

    def get_state(self, key: str, default: str = "") -> str:
        v = self.value("SELECT value FROM settings_state WHERE key=?", key)
        return default if v is None else v

    def set_state(self, key: str, value: str) -> None:
        self.run("INSERT INTO settings_state VALUES (?,?) ON CONFLICT(key) DO UPDATE "
                 "SET value=excluded.value", key, value)

    def close(self) -> None:
        self.conn.close()
