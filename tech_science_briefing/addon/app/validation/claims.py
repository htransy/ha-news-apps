"""Kiểm toán từng tuyên bố trong bản nháp bằng quy tắc, đối chiếu với bằng chứng trong SQLite."""

from __future__ import annotations

import json
from typing import Any

from ..database import Database
from ..evidence.store import support_text
from ..reporting.draft import Draft, iter_claims
from ..research import classify
from ..research.catalog import SECONDARY_TYPES, WEAK_TYPES
from ..research.textproc import unsupported_numbers

# Mã lỗi -> (cổng, mức độ)
RULES = {
    "NO_EVIDENCE": ("G04", "BLOCKER"), "NUMBER_UNSUPPORTED": ("G05", "BLOCKER"),
    "STABLE_VS_BETA": ("G07", "CRITICAL"), "ANNOUNCED_VS_SALE": ("G08", "CRITICAL"),
    "SECONDARY_AS_ORIGINAL": ("G09", "CRITICAL"), "RUMOR_AS_FACT": ("G09", "CRITICAL"),
    "FINANCE": ("G11", "BLOCKER"), "NOT_VIETNAMESE": ("G15", "CRITICAL"),
}


def audit_claim(claim: dict[str, Any], by_ref: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    text, ids = claim["text"], claim["evidence_ids"]
    problems = []
    unknown = [i for i in ids if i not in by_ref]
    cited = [by_ref[i] for i in ids if i in by_ref]
    if not cited or unknown:
        problems.append(("NO_EVIDENCE", "Không dẫn bằng chứng" if not unknown
                         else f"Dẫn mã không tồn tại: {', '.join(unknown)}"))
    if cited:
        if bad := unsupported_numbers(text, " ".join(map(support_text, cited))):
            problems.append(("NUMBER_UNSUPPORTED",
                             f"Số liệu không có trong bằng chứng: {', '.join(bad)}"))
        states = {e["release_state"] for e in cited}
        if conflict := classify.release_conflict(text, states):
            problems.append((conflict, f"Trạng thái bằng chứng: {', '.join(sorted(states))}"))
        kinds = {e["source_type"] for e in cited}
        if kinds <= SECONDARY_TYPES and classify.claims_original(text):
            problems.append(("SECONDARY_AS_ORIGINAL", "Nguồn thứ cấp bị gọi là công trình gốc"))
        if kinds <= WEAK_TYPES and not classify.is_hedged(text):
            problems.append(("RUMOR_AS_FACT", "Nguồn yếu nhưng câu văn không nói là chưa xác nhận"))
    if terms := classify.finance_terms(text):
        problems.append(("FINANCE", f"Nội dung tài chính: {', '.join(terms)}"))
    if not classify.is_vietnamese(text):
        problems.append(("NOT_VIETNAMESE", "Đoạn không viết bằng tiếng Việt"))
    return problems


def audit_draft(db: Database, run_id: int, rnd: int, draft: Draft,
                evidence: list[dict[str, Any]]) -> dict[str, list[tuple[str, str]]]:
    """Kiểm toán và ghi bảng claims. Trả về {khóa tuyên bố: [(mã lỗi, mô tả)]}."""
    by_ref = {e["ref"]: e for e in evidence}
    result = {}
    with db.tx():
        db.run("DELETE FROM claims WHERE run_id=? AND round_no=?", run_id, rnd)
        for c in iter_claims(draft):
            problems = audit_claim(c, by_ref)
            codes = {p[0] for p in problems}
            cited = [by_ref[i] for i in c["evidence_ids"] if i in by_ref]
            db.insert(
                "claims", run_id=run_id, round_no=rnd, claim_key=c["key"],
                section_id=c["section_id"], claim_text=c["text"],
                evidence_ids=json.dumps(c["evidence_ids"]),
                date_verified=int(bool(cited) and all(e["published_at"] for e in cited)),
                release_state_verified=int(not codes & {"STABLE_VS_BETA", "ANNOUNCED_VS_SALE"}),
                numeric_verified=int("NUMBER_UNSUPPORTED" not in codes and bool(cited)),
                contradiction_status="CONFLICT" if codes & {
                    "STABLE_VS_BETA", "ANNOUNCED_VS_SALE"} else "NONE",
                audit_result=",".join(sorted(codes)) or "PASS")
            if problems:
                result[c["key"]] = problems
    return result
