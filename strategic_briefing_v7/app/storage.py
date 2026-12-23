"""SQLite (metadata, chỉ mục) và tệp báo cáo trong /data. Không ghi đè lịch sử."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

from .util import atomic_write, dumps, iso, utcnow

TERMINAL = ("passed", "failed", "aborted")
STATUSES = (
    "idle",
    "queued",
    "loading_spec",
    "planning",
    "researching",
    "normalizing",
    "drafting",
    "validating",
    "repairing",
    "publishing",
    *TERMINAL,
)

# Mỗi phần tử là một phiên bản schema; chỉ được thêm vào cuối, không sửa phần tử cũ.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE runs(
      run_id TEXT PRIMARY KEY, command_id TEXT NOT NULL UNIQUE, action TEXT NOT NULL, reason TEXT NOT NULL,
      report_date TEXT NOT NULL, force INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
      detail TEXT NOT NULL DEFAULT '', queued_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
      provider TEXT, model TEXT, spec_sha256 TEXT, spec_version TEXT, spec_loaded_at TEXT, cutoff_at TEXT,
      outcome TEXT, score INTEGER, rounds INTEGER NOT NULL DEFAULT 0, error TEXT, usage TEXT, cost_usd REAL);
    CREATE TABLE commands(command_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, result TEXT NOT NULL);
    CREATE TABLE reports(
      id INTEGER PRIMARY KEY AUTOINCREMENT, report_date TEXT NOT NULL, revision INTEGER NOT NULL,
      run_id TEXT NOT NULL UNIQUE REFERENCES runs(run_id), outcome TEXT NOT NULL CHECK(outcome IN ('passed','not_passed')),
      score INTEGER NOT NULL, created_at TEXT NOT NULL, dir TEXT NOT NULL, markdown TEXT NOT NULL,
      search_text TEXT NOT NULL, is_test INTEGER NOT NULL DEFAULT 0, UNIQUE(report_date, revision));
    CREATE INDEX idx_reports_success ON reports(outcome, is_test, id);
    CREATE TABLE run_data(run_id TEXT NOT NULL, kind TEXT NOT NULL, json TEXT NOT NULL, PRIMARY KEY(run_id, kind));
    CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    "CREATE INDEX idx_runs_queue ON runs(status, queued_at);",
]

REPORT = "SELECT p.*, r.provider FROM reports p JOIN runs r ON r.run_id=p.run_id "


def max_score(row: dict[str, Any]) -> int:
    """Bản miễn phí chấm thang 10 theo bộ tiêu chí riêng, bản có phí chấm thang 30."""
    return 10 if row.get("provider") == "free" else 30


class Storage:
    def __init__(self, data_dir: Path) -> None:
        self.dir = data_dir
        self.reports_dir = data_dir / "reports"
        self.runs_dir = data_dir / "runs"
        for d in (self.reports_dir, self.runs_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(data_dir / "briefing.db", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self.migrate()

    # --- nền tảng ---
    def migrate(self) -> int:
        with self._lock:
            current = self._db.execute("PRAGMA user_version").fetchone()[0]
            if current > len(MIGRATIONS):
                raise RuntimeError(f"CSDL phiên bản {current} mới hơn mã ({len(MIGRATIONS)}); không hạ cấp")
            for n, sql in enumerate(MIGRATIONS[current:], current + 1):
                self._db.executescript(f"BEGIN IMMEDIATE;{sql};PRAGMA user_version={n};COMMIT;")
            return len(MIGRATIONS)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def _one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        rows = self._all(sql, *args)
        return rows[0] if rows else None

    def ping(self) -> bool:
        return self._one("SELECT 1 AS ok") is not None

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- lần chạy ---
    def update_run(self, run_id: str, **values: Any) -> None:
        cols = ",".join(f"{k}=?" for k in values)
        with self.tx() as db:
            db.execute(f"UPDATE runs SET {cols} WHERE run_id=?", (*values.values(), run_id))  # noqa: S608

    def run(self, run_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM runs WHERE run_id=?", run_id)

    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM runs ORDER BY queued_at DESC, rowid DESC LIMIT ?", limit)

    def active_run(self) -> dict[str, Any] | None:
        return self._one("SELECT * FROM runs WHERE status NOT IN ('passed','failed','aborted') ORDER BY queued_at LIMIT 1")

    def next_queued(self) -> dict[str, Any] | None:
        return self._one("SELECT * FROM runs WHERE status='queued' ORDER BY queued_at LIMIT 1")

    def latest_attempt(self) -> dict[str, Any] | None:
        rows = self.runs(1)
        return rows[0] if rows else None

    def recover_interrupted(self) -> list[str]:
        """Sau khởi động lại: đang chạy dở thành aborted, còn trong hàng đợi thì giữ nguyên."""
        with self.tx() as db:
            ids = [r[0] for r in db.execute("SELECT run_id FROM runs WHERE status NOT IN ('queued','passed','failed','aborted')")]
            db.executemany("UPDATE runs SET status='aborted', finished_at=?, error=? WHERE run_id=?", [(iso(), "Bị gián đoạn do add-on khởi động lại", i) for i in ids])
        for i in ids:
            self.write_run_file(i)
        return ids

    def write_run_file(self, run_id: str) -> None:
        if row := self.run(run_id):
            atomic_write(self.runs_dir / f"{run_id}.json", dumps(row, indent=2))

    def put_data(self, run_id: str, kind: str, obj: Any) -> None:
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO run_data VALUES(?,?,?)", (run_id, kind, dumps(obj)))

    def get_data(self, run_id: str, kind: str, default: Any = None) -> Any:
        row = self._one("SELECT json FROM run_data WHERE run_id=? AND kind=?", run_id, kind)
        return json.loads(row["json"]) if row else default

    # --- báo cáo ---
    def has_passed(self, report_date: str) -> bool:
        return self._one("SELECT 1 AS x FROM reports WHERE report_date=? AND outcome='passed' AND is_test=0", report_date) is not None

    def publish(self, run_id: str, report_date: str, outcome: str, score: int, files: dict[str, str], is_test: bool = False) -> dict[str, Any]:
        """Ghi trọn thư mục tạm rồi đổi tên; chỉ sau đó báo cáo mới có trong CSDL."""
        if not files.get("report.md", "").strip():
            raise ValueError("từ chối xuất bản báo cáo rỗng")
        with self.tx() as db:
            rev = db.execute("SELECT COALESCE(MAX(revision),0)+1 FROM reports WHERE report_date=?", (report_date,)).fetchone()[0]
            rel = f"{report_date}/r{rev}"
            final = self.reports_dir / rel
            tmp = self.reports_dir / report_date / f".tmp-{run_id}"
            shutil.rmtree(tmp, ignore_errors=True)
            for name, text in files.items():
                atomic_write(tmp / name, text)
            if final.exists():  # phần sót của lần ghi bị ngắt trước khi vào CSDL: giữ lại, không xóa
                os.replace(final, final.with_name(f"r{rev}.orphan-{utcnow():%Y%m%d%H%M%S}"))
            os.replace(tmp, final)
            md = files["report.md"]
            db.execute(
                "INSERT INTO reports(report_date,revision,run_id,outcome,score,created_at,dir,markdown,search_text,is_test) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (report_date, rev, run_id, outcome, score, iso(), rel, md, md.casefold(), int(is_test)),
            )
        return self._one(REPORT + "WHERE p.run_id=?", run_id) or {}

    def report(self, report_id: int) -> dict[str, Any] | None:
        return self._one(REPORT + "WHERE p.id=?", report_id)

    def report_for_run(self, run_id: str) -> dict[str, Any] | None:
        return self._one(REPORT + "WHERE p.run_id=?", run_id)

    def latest_success(self) -> dict[str, Any] | None:
        return self._one(REPORT + "WHERE p.outcome='passed' AND p.is_test=0 ORDER BY p.id DESC LIMIT 1")

    def latest_report(self) -> dict[str, Any] | None:
        return self._one(REPORT + "WHERE p.is_test=0 ORDER BY p.id DESC LIMIT 1")

    def previous_paid(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """(bản ĐẠT, bản phát hành) gần nhất của chế độ Có phí: bản miễn phí không có sổ HANDOFF để nối tiếp."""
        sql = REPORT + "WHERE p.is_test=0 AND r.provider<>'free'%s ORDER BY p.id DESC LIMIT 1"
        return self._one(sql % " AND p.outcome='passed'"), self._one(sql % "")

    def history(self, query: str = "", status: str = "", limit: int = 200) -> list[dict[str, Any]]:
        """Gồm cả lần chạy thất bại không có báo cáo."""
        where, args = ["r.status IN ('passed','failed','aborted')"], []
        if status in ("passed", "not_passed"):
            where.append("p.outcome=?")
            args.append(status)
        elif status == "failed":
            where.append("p.id IS NULL")
        if query:
            esc = query.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("p.search_text LIKE ? ESCAPE '\\'")
            args.append(f"%{esc}%")
        return self._all(
            "SELECT r.run_id,r.report_date,r.status,r.reason,r.started_at,r.finished_at,r.rounds,r.error,r.cost_usd,"  # noqa: S608
            "r.provider,p.id AS report_id,p.revision,p.outcome,p.score,p.is_test FROM runs r LEFT JOIN reports p ON p.run_id=r.run_id"
            f" WHERE {' AND '.join(where)} ORDER BY r.queued_at DESC LIMIT ?",
            *args,
            limit,
        )

    def prune(self, retention_days: int) -> int:
        """Chỉ dọn dữ liệu thô của lần chạy KHÔNG có báo cáo. Báo cáo không bao giờ bị xóa tự động."""
        if retention_days <= 0:
            return 0
        cutoff = iso(utcnow() - timedelta(days=retention_days))
        with self.tx() as db:
            return db.execute(
                "DELETE FROM run_data WHERE run_id IN (SELECT run_id FROM runs WHERE queued_at<?"
                " AND status IN ('failed','aborted') AND run_id NOT IN (SELECT run_id FROM reports))",
                (cutoff,),
            ).rowcount

    # --- cài đặt không nhạy cảm ---
    def settings(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value"]) for r in self._all("SELECT * FROM settings")}

    def set_setting(self, key: str, value: Any) -> None:
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, dumps(value)))
