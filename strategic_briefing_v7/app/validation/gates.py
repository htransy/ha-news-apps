"""Cổng nghiệm thu bằng mã. Mô hình không thể bỏ qua hoặc nới các kiểm tra này."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from ..research.evidence_ledger import Ledger
from ..research.modules import DATA, MODULES
from ..research.numbers import TOKEN, readings, supported
from ..spec import HANDOFF_CODES

PASS_SCORE = 27
CRITERIA = (
    "Độ mới và xác minh",
    "Vĩ mô toàn cầu/VN",
    "Tác động bậc hai",
    "Phân bổ vốn",
    "Thời sự, địa chính trị/quân sự",
    "Chính sách/xã hội/pháp lý VN",
    "Thị trường, cổ phiếu, danh mục",
    "Vàng, dầu, tỷ giá, lãi suất, dệt may",
    "Hà Nội, metro, quy hoạch, giao thông xanh",
    "Tính chiến lược và hành động",
)
CRITERION_CODE = {
    1: "H-20261110-07",
    2: "H-20261124-01",
    3: "H-20261110-07",
    4: "H-20261110-07",
    5: "H-20261110-06",
    6: "H-20261111-01",
    7: "H-20261110-01",
    8: "H-20261111-02",
    9: "H-20261110-04",
    10: "H-20261110-07",
}
SUBTITLE = "Báo cáo chiến lược tổng hợp dành cho nhà đầu tư và người ra quyết định: cập nhật 24 giờ qua, phân tích đa tầng và hàm ý hành động."
MARKET_PHRASES = ("Thị trường hiện đang định giá", "Thị trường có thể đang sai vì", "Đồng thuận thị trường đang mong manh vì")
HOTSPOT = "ĐIỂM NÓNG DƯ LUẬN: XÁC THỰC QUY ĐỊNH, QUYẾT ĐỊNH VÀ DỰ THẢO CHÍNH SÁCH"
HANOI_HEADINGS = (
    "Trọng điểm Hà Nội: cầu Trần Hưng Đạo, không gian ven sông Hồng và các trục hạ tầng chiến lược",
    "THEO DÕI QUY HOẠCH THỦ ĐÔ HÀ NỘI TẦM NHÌN 100 NĂM",
    "CHUYỂN ĐỔI GIAO THÔNG XANH VÀ HẠN CHẾ PHƯƠNG TIỆN SỬ DỤNG NHIÊN LIỆU HÓA THẠCH",
    "SÁP NHẬP PHƯỜNG, ĐIỀU CHỈNH ĐỊA GIỚI VÀ TÁC ĐỘNG ĐẾN QUẢN TRỊ ĐÔ THỊ",
)
PART9 = (
    "NGẮN HẠN",
    "TRUNG HẠN",
    "QUAN ĐIỂM NGÀNH",
    "KỊCH BẢN",
    "ƯU TIÊN TỶ TRỌNG",
    "TRUNG LẬP",
    "HẠN CHẾ TỶ TRỌNG",
    "Kịch bản tích cực",
    "Kịch bản cơ sở",
    "Kịch bản tiêu cực",
    "Kịch bản căng thẳng",
)
MIN_WORDS = {1: 250, 2: 600, 3: 600, 4: 250, 5: 250, 6: 350, 7: 250, 8: 500, 9: 250}
MIN_SOURCES = {2: 4, 3: 4, 4: 2, 5: 2, 6: 2, 7: 2, 8: 3}
PART_CRITERION = {0: 4, 1: 3, 2: 5, 3: 6, 4: 8, 5: 7, 6: 7, 7: 8, 8: 9, 9: 10}
PART_MODULE = {2: "geo", 3: "policy", 4: "hedge", 5: "market", 6: "stocks", 7: "textile", 8: "hanoi"}
TECH_HEADING = re.compile(r"^#{1,6}.*\b(AI|trí tuệ nhân tạo|chip|bán dẫn|phần mềm|công nghệ)\b", re.I | re.M)
CITE = re.compile(r"\[(S\d{3,4})\]")


@dataclass
class Issue:
    id: str
    severity: str  # critical | major | minor
    message: str
    criterion: int = 1
    part: int = 0
    module: str = ""
    code: str = ""
    gate: str = ""
    source: str = "code"
    root_cause: str = ""
    method: str = ""

    def __post_init__(self) -> None:
        self.code = self.code or CRITERION_CODE.get(self.criterion, "H-20261110-07")


@dataclass
class GateResult:
    issues: list[Issue] = field(default_factory=list)
    caps: dict[int, int] = field(default_factory=dict)

    def add(self, *a: Any, cap: int | None = None, **kw: Any) -> None:
        i = Issue(*a, **kw)
        self.issues.append(i)
        if cap is not None:
            self.caps[i.criterion] = min(cap, self.caps.get(i.criterion, 3))

    @property
    def critical(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "critical"]

    def dump(self) -> dict[str, Any]:
        return {"issues": [asdict(i) for i in self.issues], "caps": self.caps}


def opening(d: date) -> str:
    return f"BẢN TIN SÁNG NGÀY {d.day:02d} THÁNG {d.month:02d} NĂM {d.year}\n{SUBTITLE}"


def closing(d: date) -> str:
    return f"Kết thúc bản tin NGÀY {d.day:02d} THÁNG {d.month:02d} NĂM {d.year}"


def split_parts(md: str) -> dict[int, str]:
    """0 là phần đầu; 1 đến 9 là các phần; 10 là kiểm định và HANDOFF."""
    out: dict[int, str] = {}
    marks = [(0, 0)] + [(m.start(), int(m.group(1))) for m in re.finditer(r"^# PHẦN (\d)\.", md, re.M)]
    tail = re.search(r"^# TỰ ĐÁNH GIÁ CHẤT LƯỢNG", md, re.M)
    end = tail.start() if tail else len(md)
    for (s, n), nxt in zip(marks, [*(m[0] for m in marks[1:]), end], strict=True):
        out[n] = out.get(n, "") + md[s:nxt]
    if tail:
        out[10] = md[end:]
    return out


def tables(text: str) -> list[list[list[str]]]:
    out, cur = [], []
    for line in [*text.splitlines(), ""]:
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                cur.append(cells)
        elif cur:
            out.append(cur)
            cur = []
    return out


def empty_ratio(table: list[list[str]]) -> float:
    cells = [c for row in table[1:] for c in row]
    blank = sum(c in ("", "-", "…", "...", "N/A", "?") or c.casefold() in ("chưa có", "không có dữ liệu", "chưa xác minh") for c in cells)
    return blank / len(cells) if cells else 1.0


def significant(line: str) -> list[str]:
    """Số cần truy nguồn: bỏ mã, trích dẫn, ngày tháng, số văn bản, năm và số nhỏ mang tính liệt kê."""
    s = CITE.sub(" ", line)
    s = re.sub(r"tầm nhìn 100 năm", " ", s, flags=re.I)  # tên quy hoạch do đặc tả đặt, không phải số liệu
    s = re.sub(r"\bH-\d{8}-\d{2}\b|https?://\S+", " ", s)
    s = re.sub(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{4}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", s)
    s = re.sub(r"\b\d+/\d{4}/[\w\-Đ]+|\b\d+/[A-ZĐ][\w\-Đ]+", " ", s)
    out = []
    for m in TOKEN.finditer(s):
        t = m.group()
        digits = re.sub(r"\D", "", t)
        if re.fullmatch(r"(?:19|20)\d{2}", t) or (len(digits) < 3 and not re.search(r"[.,]\d", t)):
            continue
        out.append(t)
    return out


def _known(token: str, numbers: set[float]) -> bool:
    return any(supported(v, numbers) for v in readings(token))


def structure(md: str, d: date, g: GateResult) -> None:
    def bad(i: str, msg: str, **kw: Any) -> None:
        g.add(i, "critical", msg, gate="structure", **{"criterion": 10, **kw})

    if not md.startswith(opening(d) + "\n"):
        bad("opening", "Sai dòng mở đầu bắt buộc")
    if not md.rstrip("\n").endswith("\n" + closing(d)) or md.count(closing(d)) != 1:
        bad("closing", "Sai dòng kết thúc hoặc có nội dung sau dòng kết thúc")
    for h in ("LUẬN ĐỀ TRUNG TÂM CỦA NGÀY", "QUYẾT ĐỊNH PHÂN BỔ VỐN TRUNG TÂM", "TỰ ĐÁNH GIÁ CHẤT LƯỢNG", "ĐỐI CHIẾU HANDOFF KỲ TRƯỚC", "HANDOFF BẮT BUỘC CHO KỲ TIẾP THEO"):
        if not re.search(rf"^#+ {re.escape(h)}\s*$", md, re.M):
            bad(f"heading:{h}", f"Thiếu mục {h}", criterion=4 if "PHÂN BỔ" in h else 10)
    parts = split_parts(md)
    for n in range(1, 10):
        if n not in parts:
            bad(f"part{n}", f"Thiếu Phần {n}", criterion=PART_CRITERION[n], part=n)
    want = ["Tài sản/chủ đề", "Quan điểm", "Điều kiện thay đổi", "Mức độ tin cậy"]
    alloc = next((t for t in tables(parts.get(0, "")) if t[0] == want), None)
    if alloc is None:
        bad("alloc_table", "Thiếu bảng phân bổ vốn bốn cột", criterion=4)
    else:
        names = " ".join(r[0] for r in alloc[1:])
        for need in ("ACB", "HPG", "Chứng khoán Việt Nam", "Tiền mặt"):
            if need.casefold() not in names.casefold():
                bad(f"alloc:{need}", f"Bảng phân bổ vốn thiếu {need}", criterion=4)
    m = TECH_HEADING.search(md)
    if m:
        bad("tech_heading", f"Có mục công nghệ độc lập bị cấm: {m.group()[:80]}")
    if "—" in md:
        g.add("em_dash", "major", "Còn dùng em dash", criterion=10, gate="structure")
    letters = re.findall(r"[^\W\d_]", md)
    accented = sum(ord(c) > 127 for c in letters)
    if letters and accented / len(letters) < 0.12:
        bad("language", "Báo cáo không phải tiếng Việt có dấu")
    last = parts.get(10, "")
    first_table = last.split("HANDOFF BẮT BUỘC CHO KỲ TIẾP THEO")[0]
    for c in HANDOFF_CODES:
        if c not in first_table:
            bad(f"code:{c}", f"Đối chiếu HANDOFF thiếu mã {c}")


def coverage(md: str, g: GateResult) -> None:
    parts = split_parts(md)
    for n, need in MIN_WORDS.items():
        body = parts.get(n, "")
        crit, mod = PART_CRITERION[n], PART_MODULE.get(n, "")
        words = len(re.findall(r"\w+", body))
        if body and words < need:
            g.add(f"thin{n}", "critical", f"Phần {n} sơ sài: {words} từ, cần ít nhất {need}", crit, n, mod, gate="coverage", cap=1)
        if body and len(set(CITE.findall(body))) < MIN_SOURCES.get(n, 0):
            g.add(f"few_sources{n}", "critical", f"Phần {n} có dưới {MIN_SOURCES[n]} nguồn khác nhau", crit, n, mod, gate="coverage", cap=1)
        for t in tables(body):
            if empty_ratio(t) > 0.15:
                g.add(f"empty_table{n}", "critical", f"Phần {n} có bảng nhiều ô trống ({empty_ratio(t):.0%})", crit, n, mod, gate="coverage", cap=1)
                break

    def need_text(n: int, items: tuple[str, ...], crit: int) -> None:
        for s in items:
            if parts.get(n) and s.casefold() not in parts[n].casefold():
                g.add(f"text{n}:{s[:30]}", "critical", f"Phần {n} thiếu nội dung bắt buộc: {s}", crit, n, gate="coverage")

    need_text(2, MARKET_PHRASES, 5)
    need_text(3, (HOTSPOT,), 6)
    need_text(6, ("ACB", "HPG", "Không áp dụng"), 7)
    need_text(8, HANOI_HEADINGS, 9)
    need_text(9, PART9, 10)
    if parts.get(8) and not any(len(t) >= 4 and len(t[0]) >= 5 for t in tables(parts[8])):
        g.add("hanoi_matrix", "critical", "Phần 8 không có ma trận từ 3 dự án trở lên", 9, 8, "hanoi", gate="coverage", cap=1)


def data(ledger: Ledger, g: GateResult) -> None:
    cap_by_criterion = {7: 1, 8: 1, 6: 1, 5: 1, 9: 1, 2: 1}
    for key, k in DATA.items():
        if k.numeric:
            ok = ledger.best(key) is not None
        else:
            ok = bool(ledger.candidates(key))
        if ok or not (k.required or k.critical):
            continue
        proven = ledger.proven_missing(key)
        kw = {"criterion": k.criterion, "part": MODULES[k.module].parts[0], "module": k.module, "code": k.code, "gate": "data"}
        conflict = any(c["data_key"] == key and not c["resolved"] for c in ledger.conflicts)
        what = "xung đột nguồn chưa giải quyết" if conflict else "chưa có bằng chứng hợp lệ, đúng ngày, đối chiếu được"
        tail = "đã chứng minh đủ ba hướng truy tìm" if proven else "chưa có hồ sơ đủ ba hướng truy tìm"
        if k.critical:
            g.add(f"data:{key}", "critical", f"{k.label}: {what}; {tail}", cap=cap_by_criterion.get(k.criterion), **kw)
        elif not proven:
            g.add(f"data:{key}", "major", f"{k.label}: {what}; {tail}", **kw)
    projects = {e["subject"].strip().casefold() for e in ledger.candidates("hanoi_project") if e["subject"].strip()}
    if projects and len(projects) < 3:
        g.add("hanoi_projects", "critical", f"Mới có bằng chứng cho {len(projects)} dự án Hà Nội, cần 3 đến 5", 9, 8, "hanoi", gate="data", cap=1)
    news = {e["source_id"] for e in ledger.candidates("intl_news")}
    if news and ledger.independent(news) < 2:
        g.add("intl_independent", "critical", "Tin quốc tế trọng điểm chưa có hai nguồn độc lập", 5, 2, "geo", gate="evidence", cap=1)
    policy = [e for e in ledger.candidates("vn_policy")]
    if policy and not any(e["source_type"] in ("official", "primary") for e in policy):
        g.add("policy_official", "major", "Hồ sơ chính sách chưa có văn bản gốc hoặc nguồn chính thức", 6, 3, "policy", gate="evidence", cap=1)
    for c in ledger.conflicts:
        if not c["resolved"]:
            k = DATA[c["data_key"]]
            g.add(
                f"conflict:{c['data_key']}",
                "major",
                f"Mâu thuẫn chưa xử lý ở {c['label']}: " + "; ".join(f"{v['value']:g} ({', '.join(v['sources'])})" for v in c["values"]),
                1,
                MODULES[k.module].parts[0],
                k.module,
                k.code,
                gate="evidence",
                cap=1,
            )


def citations(md: str, ledger: Ledger, extra_numbers: set[float], g: GateResult) -> None:
    """Mã nguồn phải tồn tại, số trong câu phải có ở đúng nguồn được dẫn."""
    parts = split_parts(md)
    unknown = sorted(set(CITE.findall(md)) - set(ledger.sources))
    if unknown:
        g.add("unknown_source", "critical", f"Trích dẫn không có trong sổ nguồn: {', '.join(unknown[:8])}", 1, gate="citation", cap=1)
    by_src: dict[str, set[float]] = {}
    for e in ledger.evidence:
        s = by_src.setdefault(e["source_id"], set())
        if e["value_number"] is not None:
            s.add(e["value_number"])
        for m in TOKEN.finditer(" ".join(map(str, (e["claim"], e["value"], e["notes"], e["period"])))):
            s |= readings(m.group())
    everything = set().union(extra_numbers, *by_src.values())
    for n in range(10):
        total, uncited, wrong, invented = 0, [], [], []
        for line in parts.get(n, "").splitlines():
            toks = significant(line)
            if not toks:
                continue
            total += len(toks)
            ids = [i for i in CITE.findall(line) if i in ledger.sources]
            if ids:
                allowed = extra_numbers.union(*(by_src.get(i, set()) | ledger._source_numbers(i) for i in ids))
                wrong += [t for t in toks if not _known(t, allowed)]
            else:
                bad = [t for t in toks if not _known(t, extra_numbers)]
                uncited += [t for t in bad if _known(t, everything)]
                invented += [t for t in bad if not _known(t, everything)]
        if not total:
            continue
        mod = PART_MODULE.get(n, "")
        for name, items, msg in (("invented", invented, "số không có trong sổ bằng chứng"), ("miscited", wrong, "số không có ở nguồn được dẫn")):
            if items:
                sev = "critical" if len(items) >= 5 or len(items) / total > 0.1 else "major"
                g.add(f"{name}{n}", sev, f"Phần {n}: {len(items)}/{total} {msg}: {', '.join(items[:8])}", 1, n, mod, gate="citation", cap=1 if sev == "critical" else 2)
        if uncited:
            sev = "major" if len(uncited) / total > 0.1 else "minor"
            g.add(f"uncited{n}", sev, f"Phần {n}: {len(uncited)}/{total} số thiếu nguồn ngay tại câu: {', '.join(uncited[:8])}", 1, n, gate="citation")


def calculations(md: str, calc: dict[str, Any], g: GateResult) -> None:
    from ..research.numbers import vn

    part6 = split_parts(md).get(6, "")
    pf = calc.get("portfolio")
    if not pf:
        g.add("pnl_missing", "critical", "Chưa tính được lãi/lỗ danh mục vì thiếu giá ACB hoặc HPG", 7, 6, "stocks", gate="calc", cap=1)
    else:
        need = [vn(r[f]) for r in pf["rows"] for f in ("value", "pnl")] + [vn(pf["value"]), vn(pf["pnl"])]
        lost = [x for x in need if x not in part6]
        if lost:
            g.add("pnl_mismatch", "critical", f"Phần 6 thiếu hoặc sai kết quả tính danh mục: {', '.join(lost)}", 7, 6, gate="calc", cap=1)
    if not calc.get("gold"):
        part4 = split_parts(md).get(4, "")
        for line in part4.splitlines():
            if re.search(r"(chênh lệch|cao hơn|thấp hơn)", line, re.I) and re.search(r"quy đổi", line, re.I) and significant(line):
                g.add("gold_unsynced", "critical", "Tính chênh lệch vàng khi ba giá không cùng thời điểm", 8, 4, "hedge", gate="calc", cap=1)
                break


def evaluate(md: str, d: date, ledger: Ledger, calc: dict[str, Any], extra_numbers: set[float]) -> GateResult:
    g = GateResult()
    structure(md, d, g)
    coverage(md, g)
    data(ledger, g)
    citations(md, ledger, extra_numbers, g)
    calculations(md, calc, g)
    return g


def final_scores(raw: dict[int, int], g: GateResult, previous: dict[int, int] | None = None, improved: set[int] | None = None) -> dict[int, int]:
    """Điểm = điểm kiểm định viên, bị chặn trần bởi cổng, và không được tăng ở tiêu chí không có cải thiện có bằng chứng."""
    out = {}
    for c in range(1, 11):
        s = max(0, min(3, int(raw.get(c, 0)), g.caps.get(c, 3)))
        if previous is not None and c not in (improved or set()):
            s = min(s, previous[c])
        out[c] = s
    return out


def verdict(scores: dict[int, int], criticals: int) -> str:
    return "passed" if sum(scores.values()) >= PASS_SCORE and criticals == 0 else "not_passed"
