"""Mười tiêu chí riêng của bản Miễn phí và phần dựng báo cáo. Không so được với thang 50."""

from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import Any
from zoneinfo import ZoneInfo

from ..evidence.store import EvidenceStore
from ..reporting.render import _day, details, h, p, table
from ..research.catalog import RESEARCH_SECTIONS, SECTIONS, SOURCE_LABELS
from ..research.textproc import same_story
from ..state_machine import FREE_MAX, FREE_PASS
from .notes import points_source, problem

# (tên, bắt buộc). Trượt tiêu chí bắt buộc thì chưa đạt dù đủ điểm.
CRITERIA = (
    ("Có ít nhất 12 tin trong 3 ngày", True),
    ("Tin từ ít nhất 8 nguồn phát hành", False),
    ("Có tin ở ít nhất 8 trên 15 lĩnh vực", False),
    ("Có ít nhất 3 công trình khoa học", False),
    ("Ít nhất 40% tin lấy từ nguồn gốc", False),
    ("Đọc được ít nhất 80% nguồn", False),
    ("Có bản tiếng Việt cho 80% tin và 3 điểm chính", False),
    ("Mọi tin có liên kết gốc và ngày đăng", True),
    ("Mọi con số trong phần tiếng Việt có trong nguồn", True),
    ("Không lặp tin trong bản này và 15 ngày trước", True),
)
INTRO = ("Tin công nghệ và khoa học trong 3 ngày gần nhất, lấy từ RSS và API công khai. Mã chọn tin, "
         "AI miễn phí (nếu có) chỉ dịch và tóm tắt. Bấm mã nguồn để mở trang gốc.")
Item = dict[str, Any]


def source_health(store: EvidenceStore) -> tuple[int, int, list[str]]:
    """(số nguồn đọc được, tổng số nguồn, tên nguồn lỗi), tính theo lần thử cuối của mỗi nguồn."""
    rows = store.db.all("SELECT provider, query_text, MAX(status='OK') ok, MAX(error_code) err FROM "
                        "queries WHERE run_id=? GROUP BY kind, query_text ORDER BY id", store.run_id)
    bad = [f"{r['provider']}: {r['err'] or 'không trả lời'}" for r in rows if not r["ok"]]
    return len(rows) - len(bad), len(rows), bad


def evaluate(store: EvidenceStore, items: list[Item], notes: dict[str, Any]) -> list[dict[str, Any]]:
    """Tính lại từ dữ liệu, không tin bước trước đã lọc đúng."""
    good, total, _ = source_health(store)
    n = len(items)
    pubs = {i["publisher"] for i in items}
    sections = {i["section_id"] for i in items}
    papers = sum(i["source_type"] in ("PEER_REVIEWED", "PREPRINT") for i in items)
    primary = sum(bool(i["is_primary"]) for i in items)
    by_ref = {i["ref"]: i for i in items}
    vi, points = notes["items"], [*notes["points"], *notes["outlook"]]
    linked = sum(i["url"].startswith(("http://", "https://")) and bool(i["published_at"]) for i in items)
    wrong = sum(bool(t and problem(t, f"{by_ref[r]['title']}\n{by_ref[r]['text']}",
                                   by_ref[r]["published_at"]))
                for r, v in vi.items() for t in (v["title"], v["summary"]))
    wrong += sum(any(r not in by_ref for r in x["refs"])
                 or bool(problem(x["text"], points_source(x["refs"], by_ref, vi))) for x in points)
    repeats = sum(store.is_repeat(i["title"], i["canonical_url"]) for i in items)
    repeats += sum(same_story(a["title"], b["title"]) for a, b in combinations(items, 2))
    facts = (
        (n >= 12, f"{n} tin"),
        (len(pubs) >= 8, f"{len(pubs)} nguồn"),
        (len(sections) >= 8, f"{len(sections)}/15 lĩnh vực"),
        (papers >= 3, f"{papers} công trình"),
        (bool(n) and primary >= .4 * n, f"{primary}/{n} tin"),
        (bool(total) and good >= .8 * total, f"{good}/{total} nguồn"),
        (bool(n) and len(vi) >= .8 * n and len(notes["points"]) >= 3,
         f"{len(vi)}/{n} tin, {len(notes['points'])} điểm chính"),
        (bool(n) and linked == n, f"{linked}/{n} tin"),
        (wrong == 0, f"{wrong} lỗi, đã loại {sum(notes['dropped'].values())} câu trước khi in"),
        (repeats == 0, f"{repeats} tin lặp"),
    )
    return [{"rule": f"F{k:02}", "name": name, "required": req, "ok": bool(ok), "detail": detail}
            for k, ((name, req), (ok, detail)) in enumerate(zip(CRITERIA, facts, strict=True), 1)]


def _story(i: Item, vi: dict[str, dict[str, str]], tz: ZoneInfo) -> dict[str, Any]:
    v = vi.get(i["ref"], {})
    rows = [["Nguồn", f"{i['publisher']} ({SOURCE_LABELS[i['source_type']]}), {_day(i['published_at'], tz)}"]]
    if v:
        rows.append(["Tiêu đề gốc", i["title"]])
    brief = v.get("summary", "") if v else i["text"].removeprefix(i["title"]).strip()[:260].replace("\n", " ")
    if not v and len(brief) == 260:
        brief = brief.rsplit(" ", 1)[0] + "..."
    return {"type": "card", "title": v.get("title") or i["title"], "text": brief, "refs": [i["ref"]],
            "rows": rows}


def build(store: EvidenceStore, tz: ZoneInfo, items: list[Item], notes: dict[str, Any],
          checks: list[dict[str, Any]], problems: list[str]) -> dict[str, Any]:
    run = store.db.one("SELECT * FROM runs WHERE id=?", store.run_id)
    assert run is not None
    y, m, d = map(int, run["report_date"].split("-"))
    date = f"NGÀY {d} THÁNG {m} NĂM {y}"
    score = sum(c["ok"] for c in checks)
    vi = notes["items"]

    first: list[dict[str, Any]] = [p(x["text"], x["refs"]) for x in notes["points"]]
    if not first:
        seen: Counter[str] = Counter()
        first = [p("Kỳ này không có tóm tắt của AI. Dưới đây là tin đứng đầu một số lĩnh vực, do mã "
                   "xếp hạng.")]
        for i in items:
            if not seen[i["group_id"]]:
                seen[i["group_id"]] += 1
                first.append(p(vi.get(i["ref"], {}).get("title") or i["title"], [i["ref"]],
                               SECTIONS[i["section_id"]]))
    if notes["outlook"]:
        first += [h("Nhận định ngắn"), p("AI suy luận từ các tin trong bản này, chưa có người kiểm lại."),
                  *(p(x["text"], x["refs"]) for x in notes["outlook"])]
    blocks: list[tuple[str, list[dict[str, Any]]]] = [("Điểm chính", first)]
    for s in RESEARCH_SECTIONS:
        rows = [_story(i, vi, tz) for i in items if i["section_id"] == s]
        blocks.append((SECTIONS[s], rows or [p("Không có tin phù hợp trong 3 ngày qua.")]))

    good, total, bad = source_health(store)
    verdict = f"ĐẠT {score}/{FREE_MAX} tiêu chí" if not problems else "CHƯA ĐẠT: " + "; ".join(problems)
    end = [p(verdict + ".", label="Kết luận"),
           p(f"Cần từ {FREE_PASS} trên {FREE_MAX} tiêu chí và đủ mọi tiêu chí bắt buộc. Bộ tiêu chí này "
             "riêng cho bản Miễn phí, không so được với thang 50 của bản Có phí."),
           table(["Tiêu chí", "Kết quả", "Chi tiết"],
                 [[c["name"] + (" (bắt buộc)" if c["required"] else ""), "Đạt" if c["ok"] else "Chưa đạt",
                   c["detail"]] for c in checks]),
           p(notes["model"] or "Không dùng", label="AI"),
           p(f"{good} trên {total} nguồn đọc được.", label="Nguồn tin")]
    if gaps := [*notes["limits"], *(f"Không đọc được {x}" for x in bad)]:
        end.append(details("Dữ liệu còn thiếu", [table(["Nội dung"], [[x] for x in gaps])]))
    blocks.append(("Tự đánh giá bản Miễn phí", end))
    return {
        "title": f"BẢN TIN CÔNG NGHỆ & KHOA HỌC {date} (BẢN MIỄN PHÍ)", "zone": "(múi giờ Asia/Bangkok)",
        "intro": INTRO, "report_date": run["report_date"], "mode": "free",
        "status": ("ĐẠT" if not problems else "CHƯA ĐẠT") + " TIÊU CHÍ BẢN MIỄN PHÍ",
        "dry_run": bool(run["dry_run"]),
        "sections": [{"id": n, "title": t, "blocks": b} for n, (t, b) in enumerate(blocks, 1)],
        "sources": {i["ref"]: {"url": i["url"], "title": i["title"], "publisher": i["publisher"],
                               "type": SOURCE_LABELS[i["source_type"]],
                               "published": _day(i["published_at"], tz),
                               "accessed": _day(i["fetched_at"], tz)} for i in items},
        "closing": f"Kết thúc bản tin {date}",
    }
