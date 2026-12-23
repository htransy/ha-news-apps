"""Ma trận bao phủ: trạng thái từng (nhóm, mục) tính từ nhật ký truy vấn thật."""

from __future__ import annotations

from ..database import Database, utcnow
from ..research.catalog import COVERAGE_PAIRS, RESEARCH_SECTIONS

MIN_LOOKUPS, MIN_CHECKED = 2, 3


def evaluate(db: Database, run_id: int, group: str, section: int) -> tuple[str, str, int, int]:
    ev = db.all(
        "SELECT e.verification_status v, e.freshness f, s.id sid, s.is_primary p FROM evidence e "
        "JOIN sources s ON s.id=e.source_id WHERE e.run_id=? AND e.section_id=? "
        "AND (e.group_id=? OR ?=18) AND e.novelty_status='NEW'", run_id, section, group, section)
    sources = len({r["sid"] for r in ev})
    primary = len({r["sid"] for r in ev if r["p"]})
    fresh = [r for r in ev if r["f"] in ("H24", "D3")]
    verified = sum(r["v"] == "VERIFIED" for r in fresh)
    partial = len({r["sid"] for r in fresh if r["v"] == "PARTIAL"})
    if verified or partial >= 2:
        return ("SUFFICIENT_EVIDENCE",
                f"{len(fresh)} bằng chứng mới, {verified} đã xác minh từ nguồn gốc",
                sources, primary)
    like = f"%,{section},%"
    lookups = db.value("SELECT COUNT(DISTINCT query_text) FROM queries WHERE run_id=? AND "
                       "group_id=? AND section_ids LIKE ? AND status='OK'", run_id, group, like)
    checked = db.value("SELECT COUNT(*) FROM candidates WHERE run_id=? AND group_id=? AND "
                       "section_id=? AND status IN ('REJECTED','EXTRACTED')",
                       run_id, group, section)
    pending = db.value("SELECT COUNT(*) FROM candidates WHERE run_id=? AND group_id=? AND "
                       "section_id=? AND status='FETCHED'", run_id, group, section)
    detail = f"{lookups} lượt tra cứu, {checked} nguồn đã kiểm tra"
    if pending:
        return "MISSING_REVIEW", f"{detail}, {pending} nguồn đã mở chưa phân tích", sources, primary
    if lookups >= MIN_LOOKUPS and checked >= MIN_CHECKED:
        why = "chỉ có bằng chứng yếu hoặc trùng" if ev else "không nguồn nào đủ chuẩn"
        return "REVIEWED_NO_QUALIFYING_NEWS", f"{detail}, {why}", sources, primary
    return ("MISSING_REVIEW",
            f"{detail}, cần tối thiểu {MIN_LOOKUPS} lượt và {MIN_CHECKED} nguồn", sources, primary)


def update_coverage(db: Database, run_id: int) -> list[tuple[str, int]]:
    """Cập nhật toàn bộ ma trận, trả về các cặp còn THIẾU RÀ SOÁT."""
    missing = []
    with db.tx():
        for group, section in COVERAGE_PAIRS:
            status, reason, count, primary = evaluate(db, run_id, group, section)
            db.run("INSERT INTO coverage VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id, group_id, "
                   "section_id) DO UPDATE SET status=excluded.status, reason=excluded.reason, "
                   "source_count=excluded.source_count, "
                   "primary_source_count=excluded.primary_source_count, "
                   "last_checked_at=excluded.last_checked_at, "
                   "remediation_needed=excluded.remediation_needed",
                   run_id, group, section, status, reason, count, primary, utcnow(),
                   int(status == "MISSING_REVIEW"))
            if status == "MISSING_REVIEW":
                missing.append((group, section))
    return missing


_RANK = ["MISSING_REVIEW", "REVIEWED_NO_QUALIFYING_NEWS", "SUFFICIENT_EVIDENCE"]


def section_status(db: Database, run_id: int) -> dict[int, dict[str, str]]:
    """Gộp theo mục: một nhóm còn thiếu thì cả mục là thiếu; ngược lại lấy trạng thái tốt nhất."""
    out: dict[int, dict[str, str]] = {}
    for s in RESEARCH_SECTIONS:
        rows = db.all("SELECT * FROM coverage WHERE run_id=? AND section_id=?", run_id, s)
        states = [r["status"] for r in rows]
        status = "MISSING_REVIEW" if not states or "MISSING_REVIEW" in states else max(states, key=_RANK.index)
        out[s] = {"status": status,
                  "reason": "; ".join(f"{r['group_id']}: {r['reason']}" for r in rows)}
    return out
