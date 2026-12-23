"""Cổng nghiệm thu cứng bằng mã. Kết quả từng cổng được ghi vào validation_results."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from ..database import Database
from ..evidence.coverage import section_status
from ..evidence.store import EvidenceStore
from ..reporting.draft import Draft
from ..research import classify
from ..research.catalog import COVERAGE_LABELS, SECONDARY_TYPES, SECTIONS
from ..research.textproc import similarity
from .claims import RULES

GATES = {
    "G01": "Đủ 21 mục", "G02": "Trạng thái bao phủ hợp lệ", "G03": "Không còn mục thiếu rà soát",
    "G04": "Tuyên bố có bằng chứng", "G05": "Số liệu có nguồn", "G06": "Ngày không mâu thuẫn",
    "G07": "Không nhầm ổn định với thử nghiệm", "G08": "Không nhầm công bố với mở bán",
    "G09": "Không nhầm bình luận hoặc tin đồn với bài gốc", "G10": "URL nguồn hợp lệ",
    "G11": "Không có nội dung tài chính", "G12": "Không trùng quá mức trong 15 ngày",
    "G13": "Vòng khắc phục có hành động thật", "G14": "Không còn lỗi nghiêm trọng từ phản biện",
    "G15": "Viết bằng tiếng Việt", "G16": "Dòng mở và dòng kết đúng mẫu",
    "G17": "Lượt phản biện đã chạy", "G18": "Đủ số chủ đề, diễn biến và khuyến nghị",
}
MAX_DUPLICATE = 0.3


def remediation_actions(db: Database, run_id: int, rnd: int) -> dict[str, int]:
    """Đếm hành động thật của một vòng từ SQLite, không dựa vào lời kể."""
    return {
        "truy_van": db.value("SELECT COUNT(*) FROM queries WHERE run_id=? AND remediation_round=? "
                             "AND status<>'RUNNING'", run_id, rnd),
        "bang_chung_moi": db.value("SELECT COUNT(*) FROM evidence WHERE run_id=? AND "
                                   "remediation_round=?", run_id, rnd),
        "muc_viet_lai": db.value("SELECT COUNT(*) FROM audit_log WHERE run_id=? AND phase=? AND "
                                 "event_type='SECTION_REWRITTEN'", run_id, f"REMEDIATE_{rnd}"),
    }


class Validator:
    def __init__(self, store: EvidenceStore, rnd: int):
        self.store, self.db, self.rnd = store, store.db, rnd
        self.failures: list[dict[str, Any]] = []

    def record(self, rule: str, passed: bool, severity: str, message: str, *,
               section: int | None = None, ref: str = "", validator: str = "RULE") -> None:
        self.db.insert("validation_results", run_id=self.store.run_id, round_no=self.rnd,
                       validator_type=validator, rule_id=rule, passed=int(passed),
                       severity=severity if not passed else "INFO", message=message[:500],
                       section_id=section, evidence_ref=ref)
        if not passed:
            self.failures.append({"rule": rule, "severity": severity, "message": message,
                                  "section": section, "ref": ref})

    def run(self, draft: Draft, markdown: str, evidence: list[dict[str, Any]],
            claim_problems: dict[str, list[tuple[str, str]]],
            critic: dict[str, Any] | None) -> list[dict[str, Any]]:
        with self.db.tx():
            self.db.run("DELETE FROM validation_results WHERE run_id=? AND round_no=?",
                        self.store.run_id, self.rnd)
            self._structure(markdown)
            self._coverage()
            self._claims(claim_problems)
            self._evidence(draft, evidence)
            self._finance(markdown)
            self._duplicates(draft, evidence)
            self._remediation()
            self._critic(critic)
            self._quantity(draft)
            failed = {f["rule"] for f in self.failures}
            for rule, name in GATES.items():
                if rule not in failed:
                    self.record(rule, True, "INFO", name)
        return self.failures

    def _structure(self, md: str) -> None:
        heads = re.findall(r"^## (\d+)\. (.+)$", md, re.M)
        if [(int(n), t.strip()) for n, t in heads] != list(SECTIONS.items()):
            self.record("G01", False, "BLOCKER", f"Cấu trúc mục sai, tìm thấy {len(heads)} mục")
        bodies = re.split(r"^## \d+\. .+$", md, flags=re.M)[1:]
        for i, body in enumerate(bodies, 1):
            if len(body.strip()) < 20:
                self.record("G01", False, "BLOCKER", f"Mục {i} rỗng", section=i)
        lines = [x for x in md.strip().splitlines() if x.strip()]
        if not (re.match(r"^# BẢN TIN CÔNG NGHỆ & KHOA HỌC NGÀY \d+ THÁNG \d+ NĂM \d{4}$", lines[0])
                and lines[1] == "(múi giờ Asia/Bangkok)"
                and re.match(r"^Kết thúc bản tin NGÀY \d+ THÁNG \d+ NĂM \d{4}$", lines[-1])):
            self.record("G16", False, "BLOCKER", "Dòng mở đầu hoặc dòng kết thúc sai mẫu")

    def _coverage(self) -> None:
        for s, info in section_status(self.db, self.store.run_id).items():
            if info["status"] not in COVERAGE_LABELS:
                self.record("G02", False, "BLOCKER", f"Mục {s} có trạng thái lạ", section=s)
            if info["status"] == "MISSING_REVIEW":
                self.record("G03", False, "BLOCKER",
                            f"Mục {s} thiếu rà soát. {info['reason']}", section=s)

    def _claims(self, problems: dict[str, list[tuple[str, str]]]) -> None:
        sections = {"thesis": 1, "summary": 1, "deep": 3, "trends": 19, "recommendations": 20}
        for key, items in problems.items():
            head = key.split(".")
            section = int(head[1]) if head[0] == "sections" else sections[head[0]]
            for code, message in items:
                rule, severity = RULES[code]
                self.record(rule, False, severity, f"{code}: {message}", section=section, ref=key)

    def _evidence(self, draft: Draft, evidence: list[dict[str, Any]]) -> None:
        today = self.store.now.date()
        for e in evidence:
            published = (e["published_at"] or "")[:10]
            event, state = e["event_date"], e["release_state"]
            if published and published > (today + timedelta(days=1)).isoformat():
                self.record("G06", False, "CRITICAL", f"{e['ref']}: ngày đăng ở tương lai",
                            section=e["section_id"], ref=e["ref"])
            if classify.event_after_publication(event, published, state):
                self.record("G06", False, "CRITICAL",
                            f"{e['ref']}: sự kiện {event} sau ngày đăng {published} nhưng "
                            f"trạng thái là {state}", section=e["section_id"], ref=e["ref"])
            if state == "STABLE" and classify.is_beta(e["title"]):
                self.record("G07", False, "CRITICAL", f"{e['ref']}: bản thử nghiệm ghi là ổn định",
                            section=e["section_id"], ref=e["ref"])
            if e["source_type"] in SECONDARY_TYPES and (
                    e["kind"] == "research" or e["verification_status"] == "VERIFIED"):
                self.record("G09", False, "CRITICAL", f"{e['ref']}: nguồn thứ cấp tính là bài gốc",
                            section=e["section_id"], ref=e["ref"])
            if not re.match(r"^https?://[^/\s]+\.[^/\s]+", e["url"]) or \
                    e["http_status"] not in (0, 200):
                self.record("G10", False, "BLOCKER", f"{e['ref']}: URL không hợp lệ",
                            section=e["section_id"], ref=e["ref"])
        if not evidence:
            self.record("G04", False, "BLOCKER", "Không có bằng chứng nào trong lần chạy")

    def _finance(self, md: str) -> None:
        # Bỏ địa chỉ liên kết trước khi quét để không bắt nhầm chữ trong URL.
        if terms := classify.finance_terms(re.sub(r"\]\([^)]*\)", "]", md)):
            self.record("G11", False, "BLOCKER", f"Có nội dung tài chính: {', '.join(terms)}")

    def _duplicates(self, draft: Draft, evidence: list[dict[str, Any]]) -> None:
        dup = sum(e["novelty_status"] == "DUPLICATE" for e in evidence)
        if evidence and dup / len(evidence) > MAX_DUPLICATE:
            self.record("G12", False, "CRITICAL",
                        f"{dup}/{len(evidence)} bằng chứng trùng trong 15 ngày")
        old = [r["claim"] for r in self.store.recent]
        items = draft["summary"]
        repeated = sum(any(similarity(b["text"], o) >= 0.7 for o in old) for b in items)
        if items and repeated / len(items) > MAX_DUPLICATE:
            self.record("G12", False, "CRITICAL",
                        f"{repeated}/{len(items)} diễn biến tóm lược lặp lại kỳ trước", section=1)

    def _remediation(self) -> None:
        for n in range(1, self.rnd + 1):
            ran = self.db.value("SELECT COUNT(*) FROM audit_log WHERE run_id=? AND "
                                "event_type='TRANSITION' AND phase=?", self.store.run_id,
                                f"REMEDIATE_{n}")
            if not ran or not any(remediation_actions(self.db, self.store.run_id, n).values()):
                self.record("G13", False, "CRITICAL", f"Vòng khắc phục {n} không có hành động thật")

    def _critic(self, critic: dict[str, Any] | None) -> None:
        if critic is None:
            self.record("G17", False, "CRITICAL", "Lượt phản biện AI không chạy được",
                        validator="CRITIC")
            return
        for i in critic["issues"]:
            self.record("G14", False, i["severity"], f"{i['problem']} | Cách sửa: {i['fix']}",
                        section=i["section_id"], ref=i["claim_key"], validator="CRITIC")

    def _quantity(self, draft: Draft) -> None:
        for name, items, low, high, section in (
                ("diễn biến tóm lược", draft["summary"], 5, 8, 1),
                ("chủ đề phân tích sâu", draft["deep"], 3, 5, 3),
                ("khuyến nghị", draft["recommendations"], 1, 6, 20)):
            if not low <= len(items) <= high:
                self.record("G18", False, "MAJOR", f"Có {len(items)} {name}, cần {low} đến {high}",
                            section=section)
