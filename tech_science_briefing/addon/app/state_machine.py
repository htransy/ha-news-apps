"""Máy trạng thái V3.0: chuyển trạng thái chỉ hợp lệ khi qua bảng chuyển và cổng chặn.

Mọi cổng chặn đọc lại dữ liệu trong SQLite, không tin biến trong bộ nhớ hay lời của mô hình AI.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from itertools import pairwise

from .budget import LLM, RUNTIME, limits_hit
from .database import Database, utcnow

MIN_TOTAL, MIN_SUBSCORE = 45.0, 8.0
FREE_MAX, FREE_PASS = 10, 7  # bộ tiêu chí riêng của chế độ Miễn phí
# Giới hạn khiến vòng khắc phục không thể chạy (khác với chỉ hết lượt tìm kiếm).
STOPS_REMEDIATION = {LLM, RUNTIME, "LLM_UNAVAILABLE", "REMEDIATION_ROUNDS"}


class Phase(StrEnum):
    INIT = "INIT"
    LOAD_CONFIG = "LOAD_CONFIG"
    PRECHECK = "PRECHECK"
    RESEARCH_R01 = "RESEARCH_R01"
    RESEARCH_R02 = "RESEARCH_R02"
    RESEARCH_R03 = "RESEARCH_R03"
    RESEARCH_R04 = "RESEARCH_R04"
    RESEARCH_R05 = "RESEARCH_R05"
    RESEARCH_R06 = "RESEARCH_R06"
    RESEARCH_R07 = "RESEARCH_R07"
    RESEARCH_R08 = "RESEARCH_R08"
    FREE_COLLECT = "FREE_COLLECT"
    FREE_DRAFT = "FREE_DRAFT"
    FREE_RENDER = "FREE_RENDER"
    COVERAGE_CHECK = "COVERAGE_CHECK"
    TARGETED_RESEARCH_1 = "TARGETED_RESEARCH_1"
    COVERAGE_CHECK_1 = "COVERAGE_CHECK_1"
    DRAFT = "DRAFT"
    CLAIM_AUDIT = "CLAIM_AUDIT"
    VALIDATE = "VALIDATE"
    REMEDIATE_1 = "REMEDIATE_1"
    REVALIDATE_1 = "REVALIDATE_1"
    REMEDIATE_2 = "REMEDIATE_2"
    REVALIDATE_2 = "REVALIDATE_2"
    RENDER = "RENDER"
    PUBLISH_APPROVED = "PUBLISH_APPROVED"
    PUBLISH_LIMITED = "PUBLISH_LIMITED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


P = Phase
TERMINAL = {P.PUBLISH_APPROVED, P.PUBLISH_LIMITED, P.FAILED, P.CANCELLED}
_LINEAR = [P.INIT, P.LOAD_CONFIG, P.PRECHECK, P.RESEARCH_R01, P.RESEARCH_R02, P.RESEARCH_R03,
           P.RESEARCH_R04, P.RESEARCH_R05, P.RESEARCH_R06, P.RESEARCH_R07, P.RESEARCH_R08,
           P.COVERAGE_CHECK]
TRANSITIONS: dict[Phase, set[Phase]] = {
    a: {b} for a, b in pairwise(_LINEAR)}
TRANSITIONS |= {
    P.PRECHECK: {P.RESEARCH_R01, P.FREE_COLLECT},
    P.FREE_COLLECT: {P.FREE_DRAFT},
    P.FREE_DRAFT: {P.FREE_RENDER},
    P.FREE_RENDER: {P.PUBLISH_APPROVED, P.PUBLISH_LIMITED},
    P.COVERAGE_CHECK: {P.TARGETED_RESEARCH_1, P.DRAFT},
    P.TARGETED_RESEARCH_1: {P.COVERAGE_CHECK_1},
    # Còn thiếu rà soát thì quay lại nghiên cứu, tới khi đủ hoặc chạm giới hạn có nhật ký.
    P.COVERAGE_CHECK_1: {P.TARGETED_RESEARCH_1, P.DRAFT},
    P.DRAFT: {P.CLAIM_AUDIT},
    P.CLAIM_AUDIT: {P.VALIDATE},
    P.VALIDATE: {P.REMEDIATE_1, P.RENDER},
    P.REMEDIATE_1: {P.REVALIDATE_1},
    P.REVALIDATE_1: {P.REMEDIATE_2, P.RENDER},
    P.REMEDIATE_2: {P.REVALIDATE_2},
    P.REVALIDATE_2: {P.RENDER},
    P.RENDER: {P.PUBLISH_APPROVED, P.PUBLISH_LIMITED},
}
for _p, _targets in TRANSITIONS.items():
    _targets |= {P.FAILED, P.CANCELLED}
for _p in TERMINAL:
    TRANSITIONS[_p] = set()

STATUS = {
    P.INIT: "precheck", P.LOAD_CONFIG: "precheck", P.PRECHECK: "precheck",
    P.FREE_COLLECT: "researching", P.FREE_DRAFT: "drafting", P.FREE_RENDER: "rendering",
    P.COVERAGE_CHECK: "coverage_check", P.COVERAGE_CHECK_1: "coverage_check",
    P.DRAFT: "drafting", P.CLAIM_AUDIT: "claim_audit",
    P.VALIDATE: "validating", P.REVALIDATE_1: "validating", P.REVALIDATE_2: "validating",
    P.REMEDIATE_1: "remediating_1", P.REMEDIATE_2: "remediating_2",
    P.RENDER: "rendering", P.PUBLISH_APPROVED: "approved", P.PUBLISH_LIMITED: "limited",
    P.FAILED: "failed", P.CANCELLED: "cancelled",
}
ALL_STATUSES = ["idle", "precheck", "researching", "coverage_check", "drafting", "claim_audit",
                "validating", "remediating_1", "remediating_2", "rendering", "approved",
                "limited", "failed", "cancelled"]


def status_of(phase: Phase) -> str:
    return STATUS.get(phase, "researching")


class IllegalTransition(RuntimeError):
    pass


class GuardFailed(RuntimeError):
    pass


def open_failures(db: Database, run_id: int, round_no: int) -> int:
    return db.value(
        "SELECT COUNT(*) FROM validation_results WHERE run_id=? AND round_no=? AND passed=0 "
        "AND severity IN ('BLOCKER','CRITICAL')", run_id, round_no)


def approval_problems(db: Database, run_id: int) -> list[str]:
    """Danh sách lý do chưa được nghiệm thu, tính lại hoàn toàn từ SQLite."""
    out: list[str] = []
    score = db.one("SELECT * FROM scores WHERE run_id=? ORDER BY round_no DESC LIMIT 1", run_id)
    if score is None:
        return ["Chưa có kết quả chấm điểm"]
    rnd = score["round_no"]
    if not db.value("SELECT COUNT(*) FROM validation_results WHERE run_id=? AND round_no=?",
                    run_id, rnd):
        out.append("Chưa có kết quả kiểm định của vòng cuối")
    if n := open_failures(db, run_id, rnd):
        out.append(f"Còn {n} lỗi BLOCKER/CRITICAL chưa đóng")
    subs = [score[k] for k in ("depth", "accuracy", "novelty", "coverage", "practical")]
    if round(sum(subs), 2) < MIN_TOTAL:
        out.append(f"Tổng điểm {sum(subs):.1f} dưới {MIN_TOTAL:.0f}")
    if min(subs) < MIN_SUBSCORE:
        out.append(f"Có tiêu chí {min(subs):.1f} dưới {MIN_SUBSCORE:.0f}")
    if n := db.value("SELECT COUNT(*) FROM coverage WHERE run_id=? AND status='MISSING_REVIEW'",
                     run_id):
        out.append(f"Còn {n} mục THIẾU RÀ SOÁT")
    return out


def free_problems(db: Database, run_id: int) -> list[str]:
    """Lý do bản Miễn phí chưa đạt, tính lại từ kết quả chấm trong SQLite."""
    rows = db.all("SELECT * FROM validation_results WHERE run_id=? AND validator_type='FREE' "
                  "ORDER BY id", run_id)
    if len(rows) != FREE_MAX:
        return ["Chưa chấm đủ 10 tiêu chí miễn phí"]
    out = [f"Trượt tiêu chí bắt buộc: {r['message']}" for r in rows
           if not r["passed"] and r["severity"] == "BLOCKER"]
    if (score := sum(r["passed"] for r in rows)) < FREE_PASS:
        out.append(f"Đạt {score}/{FREE_MAX} tiêu chí, cần từ {FREE_PASS}")
    return out


def round_passed(db: Database, run_id: int, round_no: int) -> bool:
    last = db.value("SELECT MAX(round_no) FROM scores WHERE run_id=?", run_id)
    return last == round_no and not approval_problems(db, run_id)


class StateMachine:
    def __init__(self, db: Database, run_id: int,
                 on_change: Callable[[Phase], None] | None = None):
        self.db, self.run_id, self.on_change = db, run_id, on_change

    @property
    def phase(self) -> Phase:
        return Phase(self.db.value("SELECT phase FROM runs WHERE id=?", self.run_id))

    def _guard(self, src: Phase, dst: Phase) -> str | None:
        db, rid = self.db, self.run_id
        free = db.value("SELECT mode FROM runs WHERE id=?", rid) == "free"
        if (dst is P.FREE_COLLECT) != free and dst in (P.FREE_COLLECT, P.RESEARCH_R01):
            return "Giai đoạn không thuộc chế độ của lần chạy này"
        if dst is P.DRAFT:
            rows = db.value("SELECT COUNT(*) FROM coverage WHERE run_id=?", rid)
            missing = db.value("SELECT COUNT(*) FROM coverage WHERE run_id=? "
                               "AND status='MISSING_REVIEW'", rid)
            if not rows:
                return "Chưa có ma trận bao phủ"
            if missing and not limits_hit(db, rid):
                return f"Còn {missing} mục THIẾU RÀ SOÁT và chưa chạm giới hạn kỹ thuật nào"
        if dst is P.RENDER and src in (P.VALIDATE, P.REVALIDATE_1):
            rnd = 0 if src is P.VALIDATE else 1
            if not round_passed(db, rid, rnd) and not limits_hit(db, rid) & STOPS_REMEDIATION:
                return f"Vòng {rnd} chưa đạt nên bắt buộc chạy REMEDIATE_{rnd + 1}"
        if dst is P.PUBLISH_APPROVED and (
                problems := (free_problems if free else approval_problems)(db, rid)):
            return "; ".join(problems)
        return None

    def go(self, dst: Phase, reason: str = "") -> None:
        src = self.phase
        if dst not in TRANSITIONS[src]:
            self.db.audit(self.run_id, src, "ILLEGAL_TRANSITION", f"{src} -> {dst}")
            raise IllegalTransition(f"{src} -> {dst}")
        if blocked := self._guard(src, dst):
            self.db.audit(self.run_id, src, "GUARD_BLOCKED", f"{src} -> {dst}: {blocked}")
            raise GuardFailed(blocked)
        with self.db.tx():
            self.db.run("UPDATE runs SET phase=?, status=? WHERE id=?",
                        dst, status_of(dst), self.run_id)
            if dst in TERMINAL:
                self.db.run(
                    "UPDATE runs SET finished_at=?, active=NULL, approved=?, limited=?, "
                    "failure_reason=COALESCE(?, failure_reason) WHERE id=?",
                    utcnow(), int(dst is P.PUBLISH_APPROVED), int(dst is P.PUBLISH_LIMITED),
                    reason or None, self.run_id)
            self.db.audit(self.run_id, dst, "TRANSITION", f"{src} -> {dst}", reason=reason)
        if self.on_change:
            self.on_change(dst)
