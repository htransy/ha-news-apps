"""Hàng đợi một luồng: chống chạy song song, chống lệnh trùng, phục hồi sau khởi động lại."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import Config
from .providers.base import ProviderError
from .storage import Storage
from .util import REDACTOR, iso, utcnow

log = logging.getLogger("job")
MAX_COMMAND_AGE_S = 6 * 3600


class Cancelled(RuntimeError):
    pass


class JobManager:
    """runner(run, progress, cancelled) thực hiện một lần chạy và trả về dict kết quả."""

    def __init__(
        self,
        cfg: Config,
        storage: Storage,
        runner: Callable[..., dict[str, Any]],
        on_change: Callable[[], None] = lambda: None,
        on_finish: Callable[[dict[str, Any]], None] = lambda run: None,
        backoff_s: float = 60.0,
    ) -> None:
        self.cfg, self.storage, self.runner = cfg, storage, runner
        self.on_change, self.on_finish, self.backoff_s = on_change, on_finish, backoff_s
        self._submit_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    def today(self) -> str:
        return datetime.now(ZoneInfo(self.cfg.timezone)).date().isoformat()

    # --- nhận lệnh ---
    def submit(self, cmd: dict[str, Any]) -> dict[str, Any]:
        """Trả về {accepted, code, message, run_id?}. Cùng command_id chỉ được xử lý một lần."""
        with self._submit_lock:
            result = self._submit(cmd)
        log.info("Lệnh %s (%s): %s", cmd.get("action"), cmd.get("reason"), result["code"])
        if result["accepted"]:
            self._wake.set()
            self.on_change()
        return result

    def _submit(self, cmd: dict[str, Any]) -> dict[str, Any]:
        def no(code: str, message: str) -> dict[str, Any]:
            return {"accepted": False, "code": code, "message": message}

        action = cmd.get("action")
        if action not in ("run", "retry", "cancel"):
            return no("bad_action", "Lệnh không hợp lệ")
        cid = str(cmd.get("command_id") or "")
        if not re.fullmatch(r"[\w.:\-]{4,80}", cid):
            return no("bad_command_id", "Thiếu hoặc sai command_id")
        ts = cmd.get("ts")
        if ts is not None:
            try:
                age = time.time() - float(ts)
            except (TypeError, ValueError):
                return no("bad_ts", "ts không hợp lệ")
            if age > MAX_COMMAND_AGE_S:
                return no("stale", "Lệnh quá cũ, bỏ qua")
        reason = str(cmd.get("reason") or "manual")[:40]
        force = cmd.get("force") is True or action == "retry"
        today = self.today()
        date = str(cmd.get("report_date") or "auto")

        with self.storage.tx() as db:
            if db.execute("SELECT 1 FROM commands WHERE command_id=?", (cid,)).fetchone():
                return no("duplicate", "Lệnh này đã được xử lý")
            active = db.execute("SELECT run_id FROM runs WHERE status NOT IN ('passed','failed','aborted') LIMIT 1").fetchone()
            passed = db.execute(
                "SELECT 1 FROM reports WHERE report_date=? AND outcome='passed' AND is_test=0"
                " AND (run_id IN (SELECT run_id FROM runs WHERE provider='free'))=?",  # bản miễn phí không chặn bản có phí và ngược lại
                (today, int(self.cfg.mode == "free")),
            ).fetchone()
            run_id = None
            if action == "cancel":
                if active:
                    self._cancel.set()
                    res = {"accepted": True, "code": "cancelling", "message": "Đang dừng", "run_id": active[0]}
                else:
                    res = no("nothing_to_cancel", "Không có tác vụ đang chạy")
            elif date not in ("auto", today):
                res = no("bad_date", "Chỉ tạo bản tin cho ngày hiện tại")
            elif active:
                res = no("busy", "Đang có tác vụ khác, không chạy song song")
            elif passed and not force:
                res = no("already_passed", "Ngày này đã có bản tin ĐẠT")
            else:
                run_id = f"{utcnow():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
                db.execute(
                    "INSERT INTO runs(run_id,command_id,action,reason,report_date,force,status,queued_at) VALUES(?,?,?,?,?,?,'queued',?)",
                    (run_id, cid, action, reason, today, int(force), iso()),
                )
                res = {"accepted": True, "code": "queued", "message": "Đã xếp hàng", "run_id": run_id}
            db.execute("INSERT INTO commands VALUES(?,?,?)", (cid, iso(), res["code"]))
            return res

    # --- vòng xử lý ---
    def start(self) -> None:
        for rid in self.storage.recover_interrupted():
            log.warning("Lần chạy %s bị gián đoạn, đánh dấu aborted", rid)
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 8.0) -> None:
        self._stop.set()
        self._cancel.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)
        # Luồng có thể đang kẹt trong lời gọi mạng: vẫn ghi nhận trung thực là bị gián đoạn.
        self.storage.recover_interrupted()

    def _loop(self) -> None:
        while not self._stop.is_set():
            run = self.storage.next_queued()
            if run is None:
                self._wake.wait(30)
                self._wake.clear()
                continue
            try:
                self.execute(run)
            except Exception:
                log.exception("Lỗi ngoài dự kiến ở vòng xử lý")
                self._stop.wait(5)

    def execute(self, run: dict[str, Any]) -> dict[str, Any]:
        rid = run["run_id"]
        self._cancel.clear()
        if self._stop.is_set():
            return run
        if run["report_date"] != self.today():
            return self._finish(rid, "aborted", error="Lệnh nằm trong hàng đợi từ ngày trước, không chạy bù")
        self.storage.update_run(rid, status="loading_spec", started_at=iso(), progress=1)
        self.on_change()

        def progress(status: str, pct: int, detail: str = "", **extra: Any) -> None:
            if self._cancel.is_set():
                raise Cancelled("Đã dừng theo yêu cầu")
            self.storage.update_run(rid, status=status, progress=pct, detail=detail[:200], **extra)
            self.on_change()

        attempts = 1 + max(0, self.cfg.job_retries)
        for n in range(1, attempts + 1):
            try:
                out = self.runner(self.storage.run(rid), progress, self._cancel.is_set)
                status = "passed" if out["outcome"] == "passed" else "failed"
                err = None if status == "passed" else out.get("error") or "Bản tin KHÔNG ĐẠT"
                return self._finish(rid, status, error=err, outcome=out["outcome"], score=out["score"], rounds=out["rounds"])
            except Cancelled as e:
                return self._finish(rid, "aborted", error=str(e))
            except ProviderError as e:
                msg = REDACTOR.clean(str(e))
                if e.retryable and n < attempts:
                    wait = self.backoff_s * 2 ** (n - 1)
                    log.warning("Lỗi tạm thời, thử lại lần %d sau %.0f giây: %s", n + 1, wait, msg)
                    self.storage.update_run(rid, detail=f"Chờ thử lại lần {n + 1}: {msg}"[:200])
                    self.on_change()
                    if self._cancel.wait(wait):
                        return self._finish(rid, "aborted", error="Đã dừng khi chờ thử lại")
                    continue
                return self._finish(rid, "failed", error=msg)
            except Exception as e:
                log.exception("Lần chạy %s thất bại", rid)
                return self._finish(rid, "failed", error=REDACTOR.clean(f"{type(e).__name__}: {e}"))
        raise AssertionError("không tới được")

    def _finish(self, rid: str, status: str, **extra: Any) -> dict[str, Any]:
        if extra.get("error"):
            extra["error"] = extra["error"][:1000]
        self.storage.update_run(rid, status=status, progress=100, finished_at=iso(), **extra)
        self.storage.write_run_file(rid)
        self.storage.prune(self.cfg.retention_days)
        run = self.storage.run(rid) or {}
        log.info("Kết thúc %s: %s", rid, status)
        self.on_change()
        self.on_finish(run)
        return run
