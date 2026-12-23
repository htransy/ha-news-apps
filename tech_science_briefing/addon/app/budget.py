"""Bộ đếm giới hạn. Lưu trong SQLite nên sau khi khởi động lại vẫn chứng minh được."""

from __future__ import annotations

from datetime import UTC, datetime

from .config import Settings
from .database import Database

SEARCH, FETCH, LLM = "SEARCH_QUERIES", "SOURCE_FETCHES", "LLM_CALLS"
RUNTIME = "RUNTIME"


class BudgetExceeded(RuntimeError):
    def __init__(self, code: str):
        super().__init__(f"Đã chạm giới hạn {code}")
        self.code = code


class Budget:
    def __init__(self, db: Database, run_id: int, settings: Settings):
        self.db, self.run_id = db, run_id
        self.limits = {SEARCH: settings.max_search_queries, FETCH: settings.max_source_fetches,
                       LLM: settings.max_llm_calls}
        self.max_seconds = settings.max_runtime_minutes * 60
        for kind, limit in self.limits.items():
            db.run("INSERT INTO usage VALUES (?,?,0,?) ON CONFLICT DO NOTHING",
                   run_id, kind, limit)
        self.started = datetime.fromisoformat(
            db.value("SELECT started_at FROM runs WHERE id=?", run_id))

    def used(self, kind: str) -> int:
        return self.db.value("SELECT used FROM usage WHERE run_id=? AND kind=?",
                             self.run_id, kind) or 0

    def remaining(self, kind: str) -> int:
        return self.limits[kind] - self.used(kind)

    def elapsed(self) -> float:
        return (datetime.now(UTC) - self.started).total_seconds()

    def check_runtime(self) -> None:
        elapsed = self.elapsed()
        if elapsed > self.max_seconds:
            self.hit(RUNTIME, used=int(elapsed), limit=self.max_seconds)
            raise BudgetExceeded(RUNTIME)

    def take(self, kind: str) -> None:
        self.check_runtime()
        used = self.used(kind)
        if used >= self.limits[kind]:
            self.hit(kind, used=used, limit=self.limits[kind])
            raise BudgetExceeded(kind)
        self.db.run("UPDATE usage SET used = used + 1 WHERE run_id=? AND kind=?",
                    self.run_id, kind)

    def hit(self, code: str, **details: object) -> None:
        """Ghi đúng loại giới hạn đã chạm, mỗi loại một lần."""
        if code in self.limits_hit():
            return
        phase = self.db.value("SELECT phase FROM runs WHERE id=?", self.run_id)
        self.db.audit(self.run_id, phase, "LIMIT_HIT", code, **details)

    def limits_hit(self) -> set[str]:
        return limits_hit(self.db, self.run_id)


def limits_hit(db: Database, run_id: int) -> set[str]:
    return {r[0] for r in db.all(
        "SELECT message FROM audit_log WHERE run_id=? AND event_type='LIMIT_HIT'", run_id)}
