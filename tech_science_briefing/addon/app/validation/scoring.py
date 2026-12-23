"""Chấm 5 tiêu chí theo công thức xác định. Phản biện AI chỉ được trừ điểm."""

from __future__ import annotations

import json
from typing import Any

from ..database import Database
from ..evidence.coverage import section_status
from ..reporting.draft import DEEP_FIELDS, Draft
from ..research.prompts import CRITERIA

MAX_DEDUCTION = 3.0


def _ratio(n: float, d: float) -> float:
    return n / d if d else 0.0


def _cap(value: float, target: float) -> float:
    """Đạt mục tiêu thì được trọn phần điểm; thấp hơn thì theo tỷ lệ."""
    return min(1.0, value / target)


def raw_scores(db: Database, run_id: int, rnd: int, draft: Draft,
               evidence: list[dict[str, Any]]) -> tuple[dict[str, float], dict[str, float]]:
    new = [e for e in evidence if e["novelty_status"] == "NEW"]
    n = len(new)
    research = [e for e in new if e["kind"] == "research"]

    def filled(e: dict[str, Any]) -> float:
        have = [e["method_summary"], e["quantitative"], e["novelty"], e["limitations"],
                e["application_value"], e["reproducibility_status"] != "NOT_STATED"]
        return sum(map(bool, have)) / len(have)

    deep = draft["deep"]
    deep_full = _ratio(sum(sum(bool(t[k]) for k in DEEP_FIELDS) / len(DEEP_FIELDS)
                           for t in deep), len(deep)) * _cap(len(deep), 3)
    claims = db.one("SELECT COUNT(*) n, SUM(audit_result='PASS') ok FROM claims "
                    "WHERE run_id=? AND round_no=?", run_id, rnd)
    assert claims is not None
    status = [v["status"] for v in section_status(db, run_id).values()]
    refs = {e["ref"]: e for e in new}
    trends = sum(len({i for i in t["evidence_ids"] if i in refs}) >= 2 for t in draft["trends"])
    recs = [r for r in draft["recommendations"] if any(i in refs for i in r["evidence_ids"])]
    themes = {r["theme"] for r in recs} - {"KHAC"}
    d = {
        "ty_le_truong_nghien_cuu_day_du": _ratio(sum(map(filled, research)), len(research)),
        "ty_le_bang_chung_co_so_lieu": _ratio(sum(bool(e["quantitative"]) for e in new), n),
        "do_day_du_phan_tich_sau": deep_full,
        "ty_le_nguon_goc": _ratio(sum(bool(e["is_primary"]) for e in new), n),
        "ty_le_tuyen_bo_dat_kiem_toan": _ratio(claims["ok"] or 0, claims["n"]),
        "ty_le_co_ngay_goc": _ratio(sum(bool(e["published_at"]) for e in new), n),
        "ty_le_da_xac_minh": _ratio(sum(e["verification_status"] == "VERIFIED" for e in new), n),
        "ty_le_trung_lap": _ratio(len(evidence) - n, len(evidence)) if evidence else 1.0,
        "ty_le_trong_72_gio": _ratio(sum(e["freshness"] in ("H24", "D3") for e in new), n),
        "xu_huong_co_2_bang_chung": trends,
        "ty_le_muc_da_ra_soat": _ratio(sum(s != "MISSING_REVIEW" for s in status), len(status)),
        "ty_le_muc_du_bang_chung": _ratio(status.count("SUFFICIENT_EVIDENCE"), len(status)),
        "khuyen_nghi_co_bang_chung": len(recs),
        "chu_de_uu_tien": len(themes),
        "ty_le_co_ung_dung": _ratio(sum(bool(e["application_value"]) for e in new), n),
    }
    s = {
        "depth": .40 * d["ty_le_truong_nghien_cuu_day_du"]
        + .20 * _cap(d["ty_le_bang_chung_co_so_lieu"], .6) + .40 * d["do_day_du_phan_tich_sau"],
        "accuracy": .35 * _cap(d["ty_le_nguon_goc"], .6)
        + .35 * d["ty_le_tuyen_bo_dat_kiem_toan"] + .15 * d["ty_le_co_ngay_goc"]
        + .15 * _cap(d["ty_le_da_xac_minh"], .6),
        "novelty": .50 * (1 - d["ty_le_trung_lap"]) + .20 * _cap(d["ty_le_trong_72_gio"], .8)
        + .30 * _cap(trends, 3),
        "coverage": .70 * d["ty_le_muc_da_ra_soat"] + .30 * _cap(d["ty_le_muc_du_bang_chung"], .6),
        "practical": .50 * _cap(len(recs), 3) + .25 * _cap(len(themes), 3)
        + .25 * _cap(d["ty_le_co_ung_dung"], .7),
    }
    return {k: round(10 * v, 2) for k, v in s.items()}, {k: round(v, 3) for k, v in d.items()}


def apply_critic(raw: dict[str, float], deductions: dict[str, Any]) -> dict[str, float]:
    """Kẹp mức trừ trong 0 đến 3, nên phản biện không bao giờ nâng được điểm."""
    out = {}
    for k in CRITERIA:
        try:
            cut = min(MAX_DEDUCTION, max(0.0, float(deductions.get(k, 0))))
        except (TypeError, ValueError):
            cut = 0.0
        out[k] = round(max(0.0, raw[k] - cut), 2)
    return out


def save_scores(db: Database, run_id: int, rnd: int, final: dict[str, float],
                raw: dict[str, float], details: dict[str, float], reason: str) -> float:
    total = round(sum(final.values()), 2)
    db.run("INSERT OR REPLACE INTO scores VALUES (?,?,?,?,?,?,?,?,?)", run_id, rnd, total,
           *(final[k] for k in CRITERIA),
           json.dumps({"diem_truoc_phan_bien": raw, "thanh_phan": details,
                       "ly_do_tru": reason}, ensure_ascii=False))
    db.run("UPDATE runs SET score_total=?, score_depth=?, score_accuracy=?, score_novelty=?, "
           "score_coverage=?, score_practical=? WHERE id=?", total,
           *(final[k] for k in CRITERIA), run_id)
    return total
