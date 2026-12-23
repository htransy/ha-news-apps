"""Dựng báo cáo 21 mục từ dữ liệu có cấu trúc rồi xuất Markdown, HTML, JSON.

HTML được tạo bằng cách escape từng chuỗi, không nhận HTML thô từ nguồn hay từ AI.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

from ..budget import FETCH, LLM, SEARCH, limits_hit
from ..evidence.coverage import section_status
from ..evidence.store import EvidenceStore
from ..research.catalog import COVERAGE_LABELS, RELEASE_LABELS, SECTIONS, SOURCE_LABELS
from ..research.classify import FRESH_LABELS
from ..research.prompts import CRITERIA
from .draft import DEEP_FIELDS, Draft, usable

INTRO = ("Báo cáo chuyên sâu buổi sáng về công nghệ, trí tuệ nhân tạo, robot, thiết bị thông minh "
         "và những thành tựu khoa học mới nhất trên thế giới, tập trung vào tiến bộ kỹ thuật, "
         "xu hướng tương lai và khả năng ứng dụng thực tế.")
CRITERIA_LABELS = dict(zip(CRITERIA, (
    "Độ sâu công nghệ và khoa học", "Độ mới, chính xác và xác minh",
    "Tính không lặp và phát hiện xu hướng", "Độ bao phủ", "Giá trị ứng dụng thực tế"),
    strict=True))
VERIFY_LABELS = {"VERIFIED": "Đủ", "PARTIAL": "Một phần", "INSUFFICIENT": "Chưa đủ"}
REPRO_LABELS = {"INDEPENDENT": "Đã có nhóm độc lập xác nhận",
                "SINGLE_STUDY": "Một nghiên cứu, chưa thấy tái lập độc lập",
                "NOT_REVIEWED": "Bản thảo chưa phản biện", "NOT_STATED": "Nguồn không nêu"}
CLASS_LABELS = {"DOT_PHA": "ĐỘT PHÁ", "CAI_TIEN": "CẢI TIẾN", "CHU_YEU_TIEP_THI": "CHỦ YẾU TIẾP THỊ"}
UPGRADE_LABELS = {"NEN_NANG_CAP": "Nên nâng cấp", "NEN_CHO": "Nên chờ", "CHUA_DANG": "Chưa đáng"}
ACTION_LABELS = {"NEN_THU": "Nên thử", "NEN_CHO": "Nên chờ",
                 "KHONG_DANG_NANG_CAP": "Không đáng nâng cấp"}
NOT_STATED = "Nguồn không nêu"


def _day(iso: str | None, tz: ZoneInfo | None = None) -> str:
    if not iso:
        return "Chưa rõ"
    if len(iso) == 10 or tz is None:
        return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"
    return datetime.fromisoformat(iso).astimezone(tz).strftime("%d/%m/%Y %H:%M")


def p(text: str, refs: list[str] | None = None, label: str = "") -> dict[str, Any]:
    return {"type": "p", "text": text, "refs": refs or [], "label": label}


def h(text: str) -> dict[str, Any]:
    return {"type": "h", "text": text}


def table(head: list[str], rows: list[list[Any]]) -> dict[str, Any]:
    return {"type": "table", "head": head, "rows": rows}


def details(title: str, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "details", "title": title, "blocks": blocks}


def card(e: dict[str, Any], tz: ZoneInfo) -> dict[str, Any]:
    """Thẻ bằng chứng: chỉ dùng trường đã qua kiểm chứng; thiếu thì ghi rõ nguồn không nêu."""
    quant = "; ".join(f"{q['label']}: {q['value']} {q['unit']}".strip()
                      for q in e["quantitative"]) or NOT_STATED
    d = e["details"]
    rows = [("Ngày gốc", f"{_day(e['published_at'], tz)} ({FRESH_LABELS[e['freshness']]})")]
    if e["event_date"]:
        rows.append(("Ngày sự kiện", _day(e["event_date"])))
    rows += [("Loại nguồn", SOURCE_LABELS[e["source_type"]]),
             ("Trạng thái", RELEASE_LABELS[e["release_state"]])]
    if e["kind"] in ("research", "robot"):
        rows += [("Phương pháp", e["method_summary"] or NOT_STATED),
                 ("Cỡ mẫu", e["sample_size"] or NOT_STATED)]
        if e["control_summary"]:
            rows.append(("Đối chứng", e["control_summary"]))
        rows += [("Số liệu", quant), ("Điểm mới", e["novelty"] or NOT_STATED),
                 ("Giới hạn", e["limitations"] or NOT_STATED),
                 ("Tái lập", REPRO_LABELS[e["reproducibility_status"]])]
    elif e["kind"] in ("product", "software"):
        rows += [("Thông số", d["specs"] or quant),
                 ("So với thế hệ trước", d["comparison"] or NOT_STATED),
                 ("Kiểm nghiệm độc lập", d["independent_test"] or NOT_STATED),
                 ("Hạn chế", e["limitations"] or NOT_STATED)]
        if d["price"]:
            rows.append(("Giá", d["price"]))
        if d["product_class"] in CLASS_LABELS:
            rows.append(("Phân loại", CLASS_LABELS[d["product_class"]]))
        if d["upgrade_advice"] in UPGRADE_LABELS:
            rows.append(("Có đáng nâng cấp", UPGRADE_LABELS[d["upgrade_advice"]]))
    elif e["quantitative"]:
        rows.append(("Số liệu", quant))
    if e["application_value"]:
        rows.append(("Ứng dụng", e["application_value"]))
    rows.append(("Mức xác minh", VERIFY_LABELS[e["verification_status"]]))
    return {"type": "card", "title": e["entity_name"], "text": e["claim"], "refs": [e["ref"]],
            "rows": [list(r) for r in rows]}


class ReportBuilder:
    def __init__(self, store: EvidenceStore, tz: ZoneInfo, context_days: int):
        self.store, self.db, self.tz, self.days = store, store.db, tz, context_days
        run = self.db.one("SELECT * FROM runs WHERE id=?", store.run_id)
        assert run is not None
        self.run = run

    def build(self, draft: Draft, approved: bool, problems: list[str]) -> dict[str, Any]:
        y, m, d = map(int, self.run["report_date"].split("-"))
        date = f"NGÀY {d} THÁNG {m} NĂM {y}"
        evidence = self.store.evidence()
        coverage = section_status(self.db, self.store.run_id)
        sections = [{"id": n, "title": t, "blocks": self._section(n, draft, evidence, coverage,
                                                                  problems)}
                    for n, t in SECTIONS.items()]
        return {
            "title": f"BẢN TIN CÔNG NGHỆ & KHOA HỌC {date}", "zone": "(múi giờ Asia/Bangkok)",
            "intro": INTRO, "report_date": self.run["report_date"],
            "status": "ĐẠT NGHIỆM THU" if approved else "CHƯA ĐẠT NGHIỆM THU",
            "dry_run": bool(self.run["dry_run"]), "sections": sections,
            "sources": {e["ref"]: {"url": e["url"], "title": e["title"],
                                   "publisher": e["publisher"],
                                   "type": SOURCE_LABELS[e["source_type"]],
                                   "published": _day(e["published_at"], self.tz),
                                   "accessed": _day(e["fetched_at"], self.tz)} for e in evidence},
            "closing": f"Kết thúc bản tin {date}",
        }

    def _section(self, n: int, draft: Draft, evidence: list[dict[str, Any]],
                 coverage: dict[int, dict[str, str]], problems: list[str]) -> list[dict[str, Any]]:
        if n == 1:
            return self._summary(draft, evidence)
        if n == 2:
            return self._timeline(evidence)
        if n == 3:
            return self._deep(draft)
        if n == 19:
            return [p(b["text"], b["evidence_ids"]) for b in draft["trends"]] or [
                p("Kỳ này chưa đủ bằng chứng để tổng hợp xu hướng.")]
        if n == 20:
            return [p(b["text"], b["evidence_ids"], ACTION_LABELS[b["action"]])
                    for b in draft["recommendations"]] or [
                p("Kỳ này chưa có khuyến nghị đủ bằng chứng.")]
        if n == 21:
            return self._assessment(coverage, problems)
        return self._topic(n, draft, coverage[n])

    def _summary(self, draft: Draft, evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_ref = {e["ref"]: e for e in evidence}
        out = []
        if draft["thesis"]["text"]:
            out.append(p(draft["thesis"]["text"], draft["thesis"]["evidence_ids"],
                         "Luận đề trung tâm"))
        for b in draft["summary"]:
            kinds = sorted({SOURCE_LABELS[by_ref[i]["source_type"]]
                            for i in b["evidence_ids"] if i in by_ref})
            out.append(p(b["text"], b["evidence_ids"], ", ".join(kinds)))
        return out or [p("Lần chạy này không thu được bằng chứng đủ chuẩn để tóm lược.")]

    def _timeline(self, evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows = sorted((e for e in evidence if e["freshness"] in ("H24", "D3")
                       and e["novelty_status"] == "NEW"),
                      key=lambda e: e["published_at"], reverse=True)
        if not rows:
            return [p("Không có diễn biến đủ chuẩn trong 24 giờ và trong 1 đến 3 ngày.")]
        return [table(["Cửa sổ", "Ngày gốc", "Diễn biến", "Phân loại nguồn", "Dẫn chứng"],
                      [[FRESH_LABELS[e["freshness"]], _day(e["published_at"], self.tz), e["claim"],
                        SOURCE_LABELS[e["source_type"]], {"refs": [e["ref"]]}]
                       for e in rows[:20]])]

    def _deep(self, draft: Draft) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for t in draft["deep"]:
            out += [h(t["title"]), {"type": "card", "title": "", "text": "",
                                    "refs": t["evidence_ids"],
                                    "rows": [[label, t[k] or NOT_STATED]
                                             for k, label in DEEP_FIELDS.items()]}]
        return out or [p("Kỳ này chưa có chủ đề đủ bằng chứng để phân tích sâu.")]

    def _topic(self, n: int, draft: Draft, info: dict[str, str]) -> list[dict[str, Any]]:
        out = [p(b["text"], b["evidence_ids"]) for b in draft["sections"].get(str(n), [])]
        out += [card(e, self.tz) for e in usable(self.store, n)]
        if out and info["status"] == "SUFFICIENT_EVIDENCE":
            return out
        note = p(f"{COVERAGE_LABELS[info['status']]}. {info['reason']}.", label="Trạng thái rà soát")
        run = self.store.run_id
        rejected = self.db.all(
            "SELECT title, reason FROM candidates WHERE run_id=? AND section_id=? AND "
            "reason IS NOT NULL AND status IN ('REJECTED','EXTRACTED') "
            "AND reason NOT LIKE '%tài chính%' "
            "ORDER BY priority DESC LIMIT 5", run, n)
        queries = self.db.all("SELECT query_text, status, result_count FROM queries WHERE run_id=? "
                              "AND section_ids LIKE ? ORDER BY id LIMIT 12", run, f"%,{n},%")
        log = details("Truy vấn và nguồn đã kiểm tra", [
            table(["Truy vấn hoặc nguồn tin", "Kết quả"],
                  [[q["query_text"], q["result_count"] if q["status"] == "OK" else "Lỗi"]
                   for q in queries] or [["Chưa có", "0"]]),
            table(["Nguồn bị loại", "Lý do"],
                  [[r["title"], r["reason"]] for r in rejected] or [["Chưa có", ""]])])
        return [note, *out, log]

    def _assessment(self, coverage: dict[int, dict[str, str]],
                    problems: list[str]) -> list[dict[str, Any]]:
        db, rid = self.db, self.store.run_id
        scores = db.all("SELECT * FROM scores WHERE run_id=? ORDER BY round_no", rid)
        used = {r["kind"]: (r["used"], r["limit_value"])
                for r in db.all("SELECT * FROM usage WHERE run_id=?", rid)}
        kinds = {r["kind"]: r["n"] for r in db.all(
            "SELECT kind, COUNT(*) n FROM queries WHERE run_id=? GROUP BY kind", rid)}
        previous = db.one("SELECT COUNT(*) n, SUM(p.status='APPROVED') ok FROM reports p JOIN runs r "
                          "ON r.id=p.run_id WHERE r.dry_run=0 AND r.id<?", rid)
        assert previous is not None
        out = [p("ĐẠT NGHIỆM THU" if not problems else "CHƯA ĐẠT NGHIỆM THU: "
                 + "; ".join(problems) + ".", label="Kết luận"),
               p(f"ỨNG VIÊN V3.0. Trước kỳ này hệ thống đã xuất {previous['n']} báo cáo thật, "
                 f"trong đó {previous['ok'] or 0} báo cáo đạt. Cần 7 kỳ liên tiếp trước khi xét "
                 "nghiệm thu chính thức.", label="Trạng thái thử nghiệm"),
               h("Ma trận bao phủ"),
               table(["Mục", "Tên", "Trạng thái", "Căn cứ"],
                     [[n, SECTIONS[n], COVERAGE_LABELS[i["status"]], i["reason"]]
                      for n, i in coverage.items()]),
               h("Điểm theo từng vòng")]
        if scores:
            names = {0: "Lần chấm đầu", 1: "Sau vòng 1", 2: "Sau vòng 2"}
            out.append(table(["Tiêu chí", *(names[s["round_no"]] for s in scores)],
                             [[CRITERIA_LABELS[c], *(f"{s[c]:.1f}" for s in scores)]
                              for c in CRITERIA]
                             + [["Tổng (đạt từ 45)", *(f"{s['total']:.1f}" for s in scores)]]))
            reason = json.loads(scores[-1]["details_json"])["ly_do_tru"]
            out.append(p("Điểm do công thức tính từ dữ liệu, phản biện AI chỉ được trừ. "
                         + (f"Lý do trừ ở vòng cuối: {reason}" if reason
                            else "Vòng cuối không bị trừ điểm.")))
        else:
            out.append(p("Lần chạy dừng trước khi chấm điểm."))
        out += [h("Nhật ký khắc phục"), *self._remediation_log(), h("Tài nguyên đã dùng"),
                table(["Loại", "Đã dùng", "Giới hạn"],
                      [["Truy vấn tìm kiếm và API", *used.get(SEARCH, (0, 0))],
                       ["Lượt tải nguồn", *used.get(FETCH, (0, 0))],
                       ["Lượt gọi mô hình AI", *used.get(LLM, (0, 0))],
                       ["Nguồn tin RSS đã đọc", kinds.get("FEED", 0), "Không đặt"]])]
        if hits := sorted(limits_hit(db, rid)):
            out.append(p(", ".join(hits) + ".", label="Giới hạn đã chạm theo nhật ký hệ thống"))
        out += [h("Tồn đọng"), *self._open_issues(), h("Bài học tìm kiếm"), *self._lessons()]
        return out

    def _remediation_log(self) -> list[dict[str, Any]]:
        from ..validation.gates import remediation_actions
        db, rid = self.db, self.store.run_id
        out = []
        for n in (1, 2):
            row = db.one("SELECT details_json FROM audit_log WHERE run_id=? AND "
                         "event_type='REMEDIATION_DONE' AND phase=? ORDER BY id DESC LIMIT 1",
                         rid, f"REMEDIATE_{n}")
            if row is None:
                continue
            info, act = json.loads(row["details_json"]), remediation_actions(db, rid, n)
            queries = db.all("SELECT query_text FROM queries WHERE run_id=? AND "
                             "remediation_round=? LIMIT 12", rid, n)
            sources = db.all("SELECT DISTINCT s.title, s.url FROM evidence e JOIN sources s ON "
                             "s.id=e.source_id WHERE e.run_id=? AND e.remediation_round=? "
                             "LIMIT 12", rid, n)
            out += [p(f"{act['truy_van']} lượt tra cứu, {act['bang_chung_moi']} bằng chứng mới, "
                      f"{act['muc_viet_lai']} lần viết lại mục, loại {info['dropped']} tuyên bố "
                      f"không có căn cứ. Lỗi trước vòng: {info['errors_before']}.",
                      label=f"Vòng {n}"),
                    details(f"Chi tiết vòng {n}", [
                        table(["Thiếu sót cần đóng"], [[x] for x in info["errors"]] or [["Không"]]),
                        table(["Truy vấn bổ sung"],
                              [[q["query_text"]] for q in queries] or [["Không có"]]),
                        table(["Nguồn mới"], [[s["title"]] for s in sources] or [["Không có"]])])]
        return out or [p("Không cần vòng khắc phục hoặc lần chạy đã chạm giới hạn trước đó.")]

    def _open_issues(self) -> list[dict[str, Any]]:
        db, rid = self.db, self.store.run_id
        last = db.value("SELECT MAX(round_no) FROM scores WHERE run_id=?", rid)
        rows = db.all("SELECT severity, rule_id, message FROM validation_results WHERE run_id=? "
                      "AND round_no=? AND passed=0 ORDER BY CASE severity WHEN 'BLOCKER' THEN 0 "
                      "WHEN 'CRITICAL' THEN 1 WHEN 'MAJOR' THEN 2 ELSE 3 END LIMIT 20", rid, last)
        # Lỗi có thể trích lại từ bị cấm; chỉ in mã lỗi cho cổng tài chính.
        return [table(["Mức", "Cổng", "Nội dung"],
                      [[r["severity"], r["rule_id"], "Có từ ngữ ngoài phạm vi trong bản nháp"
                        if "tài chính" in r["message"] else r["message"]] for r in rows])
                ] if rows else [p("Không còn lỗi mở ở vòng kiểm định cuối.")]

    def _lessons(self) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT lesson_type, group_id, pattern, validated_action FROM lessons "
                           "WHERE evidence_run_id=? LIMIT 15", self.store.run_id)
        names = {"SUCCESS": "Hiệu quả", "FAILURE": "Cần tránh", "CORRECTION": "Đã sửa"}
        return [table(["Loại", "Nhóm", "Mẫu", "Ghi nhận"],
                      [[names[r["lesson_type"]], r["group_id"] or "", r["pattern"],
                        r["validated_action"]] for r in rows])
                ] if rows else [p("Chưa ghi nhận bài học mới trong kỳ này.")]


# ---- Markdown ---------------------------------------------------------------------
def _md(text: Any) -> str:
    """Vô hiệu hóa HTML và cú pháp liên kết lọt từ nguồn vào Markdown."""
    text = re.sub(r"\s+", " ", str(text)).replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\[\]`*|\\])", r"\\\1", text)


def safe_url(url: str) -> str:
    return url if re.match(r"^https?://", url) else ""


def _md_refs(refs: list[str], sources: dict[str, Any]) -> str:
    out = []
    for r in refs:
        if r in sources and (url := safe_url(sources[r]["url"])):
            url = url.replace("(", "%28").replace(")", "%29").replace(" ", "%20")
            out.append(f"[{r}]({url})")
    return " " + " ".join(out) if out else ""


def _md_block(b: dict[str, Any], src: dict[str, Any]) -> list[str]:
    kind = b["type"]
    if kind == "h":
        return [f"### {_md(b['text'])}", ""]
    if kind == "p":
        label = f"**{_md(b['label'])}:** " if b["label"] else ""
        return [f"{label}{_md(b['text'])}{_md_refs(b['refs'], src)}", ""]
    if kind == "card":
        title = f"**{_md(b['title'])}.** " if b["title"] else ""
        head = f"{title}{_md(b['text'])}{_md_refs(b['refs'], src)}".strip()
        return [head, "", *(f"- {_md(k)}: {_md(v)}" for k, v in b["rows"]), ""]
    if kind == "table":
        def cell(c: Any) -> str:
            return _md_refs(c["refs"], src).strip() if isinstance(c, dict) else _md(c)
        return ["| " + " | ".join(map(_md, b["head"])) + " |", "|" + "---|" * len(b["head"]),
                *("| " + " | ".join(map(cell, r)) + " |" for r in b["rows"]), ""]
    return [f"**{_md(b['title'])}**", "", *(x for c in b["blocks"] for x in _md_block(c, src))]


def to_markdown(m: dict[str, Any]) -> str:
    out = [f"# {m['title']}", "", m["zone"], "", m["intro"], "", f"**{m['status']}**", ""]
    if m["dry_run"]:
        out += ["**CHẠY THỬ: toàn bộ nội dung là dữ liệu giả lập, không phải tin thật.**", ""]
    for s in m["sections"]:
        out += [f"## {s['id']}. {s['title']}", ""]
        for b in s["blocks"]:
            out += _md_block(b, m["sources"])
    out += ["### Danh sách nguồn", ""]
    out += [f"- {r}: {_md(s['title'])}. {_md(s['publisher'])}, {s['type']}, đăng {s['published']}, "
            f"truy cập {s['accessed']}.{_md_refs([r], m['sources'])}"
            for r, s in m["sources"].items()]
    return "\n".join([*out, "", m["closing"], ""])


# ---- HTML -------------------------------------------------------------------------
def _html_refs(refs: list[str], src: dict[str, Any]) -> str:
    return "".join(
        f' <a class="ref" href="{escape(url)}" target="_blank" rel="noopener noreferrer nofollow" '
        f'title="{escape(src[r]["title"])}">{escape(r)}</a>'
        for r in refs if r in src and (url := safe_url(src[r]["url"])))


def _html_block(b: dict[str, Any], src: dict[str, Any]) -> str:
    kind = b["type"]
    if kind == "h":
        return f"<h3>{escape(b['text'])}</h3>"
    if kind == "p":
        label = f"<b>{escape(b['label'])}:</b> " if b["label"] else ""
        return f"<p>{label}{escape(b['text'])}{_html_refs(b['refs'], src)}</p>"
    if kind == "card":
        title = f"<b>{escape(b['title'])}.</b> " if b["title"] else ""
        rows = "".join(f"<dt>{escape(str(k))}</dt><dd>{escape(str(v))}</dd>" for k, v in b["rows"])
        return (f'<div class="card"><p>{title}{escape(b["text"])}{_html_refs(b["refs"], src)}</p>'
                f"<dl>{rows}</dl></div>")
    if kind == "table":
        def cell(c: Any) -> str:
            return _html_refs(c["refs"], src) if isinstance(c, dict) else escape(str(c))
        head = "".join(f"<th>{escape(x)}</th>" for x in b["head"])
        body = "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>"
                       for r in b["rows"])
        return (f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
                f"<tbody>{body}</tbody></table></div>")
    inner = "".join(_html_block(c, src) for c in b["blocks"])
    return f"<details><summary>{escape(b['title'])}</summary>{inner}</details>"


def to_html_body(m: dict[str, Any]) -> str:
    ok = m["status"].startswith("ĐẠT")
    toc = "".join(f'<li><a href="#muc-{s["id"]}">{s["id"]}. {escape(s["title"])}</a></li>'
                  for s in m["sections"])
    out = [f'<nav class="toc" aria-label="Mục lục"><ul>{toc}</ul></nav><article class="report">',
           f"<h1>{escape(m['title'])}</h1><p class=\"muted\">{escape(m['zone'])}</p>",
           f"<p>{escape(m['intro'])}</p>",
           f'<p class="badge {"ok" if ok else "warn"}">{escape(m["status"])}</p>']
    if m["dry_run"]:
        out.append('<p class="badge dry">CHẠY THỬ: toàn bộ nội dung là dữ liệu giả lập, '
                   "không phải tin thật.</p>")
    for s in m["sections"]:
        body = "".join(_html_block(b, m["sources"]) for b in s["blocks"])
        out.append(f'<section id="muc-{s["id"]}"><h2>{s["id"]}. {escape(s["title"])}</h2>'
                   f"{body}</section>")
    items = "".join(f"<li>{_html_refs([r], m['sources'])} {escape(s['title'])}. "
                    f"{escape(s['publisher'] or '')}, {escape(s['type'])}, đăng "
                    f"{escape(s['published'])}, truy cập {escape(s['accessed'])}.</li>"
                    for r, s in m["sources"].items())
    out.append(f"<details><summary>Danh sách nguồn ({len(m['sources'])})</summary>"
               f"<ul>{items}</ul></details><p><b>{escape(m['closing'])}</b></p></article>")
    return "".join(out)


def to_html_document(m: dict[str, Any], css: str) -> str:
    return ('<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "style-src 'unsafe-inline'\">"
            f"<title>{escape(m['title'])}</title><style>{css}</style></head><body><main>"
            f"{to_html_body(m)}</main></body></html>")

