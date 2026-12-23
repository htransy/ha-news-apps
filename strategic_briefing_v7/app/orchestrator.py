"""Điều phối 9 giai đoạn: đặc tả, kỳ trước, kế hoạch, thu thập, chuẩn hóa, nháp, kiểm định, sửa, xuất bản."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import prompts as P
from . import spec as spec_mod
from .config import Config
from .providers import base
from .research import source_policy
from .research.evidence_ledger import Ledger
from .research.modules import DATA, MODULES, D
from .research.numbers import TOKEN, readings, vn
from .storage import Storage
from .util import REDACTOR, dumps, iso, to_local
from .validation import calc, gates
from .web.render import render_report

log = logging.getLogger("orchestrator")
Progress = Callable[..., None]
RESEARCH_SHARE, REPAIR_SHARE = 0.6, 0.85
DONE, PARTIAL, OPEN = "HOÀN THÀNH", "HOÀN THÀNH MỘT PHẦN", "CHƯA HOÀN THÀNH"
PRIORITIES = ("THẤP", "TRUNG BÌNH", "CAO", "RẤT CAO")
AI_CODE = "H-20261110-05"
PART_MODULES = {
    1: tuple(MODULES),
    2: ("geo", "macro"),
    3: ("policy", "education", "macro"),
    4: ("hedge",),
    5: ("market",),
    6: ("stocks", "market"),
    7: ("textile", "hedge"),
    8: ("hanoi",),
    9: tuple(MODULES),
}


class EvidenceGateError(RuntimeError):
    pass


def cell(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text)).replace("|", "/").strip() or "Không có"


def table(head: list[str], rows: list[list[Any]]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(cell, r)) + " |" for r in rows)])


def tidy(text: str) -> str:
    """Chuẩn hóa cơ học, không đổi nghĩa: bỏ em dash, hạ cấp tiêu đề để khung phần do mã kiểm soát."""
    text = re.sub(r"\s*—\s*", ", ", text)
    return re.sub(r"^#{1,2} (?=\S)", "### ", text, flags=re.M).strip()


class Orchestrator:
    def __init__(
        self,
        cfg: Config,
        storage: Storage,
        provider_factory: Callable[[Config, base.Meter], base.Provider] = base.create,
        fetch: Callable[[str], str] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.cfg, self.storage, self.provider_factory = cfg, storage, provider_factory
        self.fetch = fetch or (lambda url: source_policy.fetch_text(url, cfg.max_source_bytes))
        self.now = now or (lambda: datetime.now(ZoneInfo(cfg.timezone)))

    def __call__(self, run: dict[str, Any], progress: Progress, cancelled: Callable[[], bool]) -> dict[str, Any]:
        return _Run(self, run, progress, cancelled).go()


class _Run:
    def __init__(self, o: Orchestrator, run: dict[str, Any], progress: Progress, cancelled: Callable[[], bool]) -> None:
        self.o, self.cfg, self.db = o, o.cfg, o.storage
        self.run, self.rid, self.progress, self.cancelled = run, run["run_id"], progress, cancelled
        self.limits: list[str] = []
        self.rounds: list[dict[str, Any]] = []
        self.plan: dict[str, Any] = {}

    # --- luồng chính ---
    def go(self) -> dict[str, Any]:
        cfg = self.cfg
        # 0. Đặc tả
        spec_mod.ensure_seeded(cfg.spec_path, cfg.seed_spec_path)
        self.spec = spec_mod.load(cfg.spec_path)
        self.positions = calc.positions_from_spec(self.spec.text)
        self.part_titles = {int(n): t.strip() for n, t in re.findall(r"^## PHẦN (\d)\. (.+)$", self.spec.text, re.M)}
        now = self.o.now()
        self.day = date.fromisoformat(self.run["report_date"])
        holidays = {date.fromisoformat(h) for h in cfg.market_holidays}
        self.cutoff = iso(now)
        ck = self.db.get_data(self.rid, "checkpoint") or {}
        # Lấy mức dùng đã ghi ở bảng runs: gồm cả phần tiêu sau checkpoint cuối, để trần chi phí không bị vượt khi thử lại.
        self.meter = base.Meter(cfg, json.loads((self.db.run(self.rid) or {}).get("usage") or "null") or ck.get("usage"))
        self.progress(
            "loading_spec",
            3,
            "Đã nạp đặc tả",
            spec_sha256=self.spec.sha256,
            spec_version=self.spec.version,
            spec_loaded_at=iso(),
            cutoff_at=self.cutoff,
            provider=cfg.provider,
            model=cfg.effective_model(),
        )
        self.provider = self.o.provider_factory(cfg, self.meter)
        self.ledger = Ledger(self.day, calc.last_session(now, holidays), cfg.max_sources)
        try:
            return self._pipeline(ck)
        finally:
            self._save_usage()

    def _pipeline(self, ck: dict[str, Any]) -> dict[str, Any]:
        # 1. Kỳ trước
        self._load_previous()
        # 2. Kế hoạch
        done: list[str] = []
        if ck:
            self.ledger.load(ck["ledger"])
            self.plan, done = ck["plan"], ck["done"]
        else:
            self.progress("planning", 6, "Lập kế hoạch nghiên cứu")
            res = self.provider.structured(self.spec.text, P.RESEARCHER, P.plan_prompt(self.when(), self.previous_text), P.PLAN_SCHEMA, "plan")
            self.plan = {m["module"]: m for m in res.structured_data.get("modules", []) if m.get("module") in MODULES}
        self.db.put_data(
            self.rid,
            "plan",
            {
                k: {
                    "title": m.title,
                    "priority_sources": m.sources,
                    "alternatives": [m.alt_a, m.alt_b],
                    "done_when": m.done,
                    "codes": m.codes,
                    "data": [{"key": d.key, "label": d.label, "freshness": d.freshness, "gate": "data"} for d in D if d.module == k],
                    **{f: self.plan.get(k, {}).get(f, []) for f in ("focus", "queries")},
                }
                for k, m in MODULES.items()
            },
        )
        # 3. Thu thập
        self._research_all([m for m in MODULES if m not in done], done)
        if not self.ledger.sources or not self.ledger.evidence:
            raise EvidenceGateError("Cổng bằng chứng: nhà cung cấp không trả về nguồn kiểm tra được, không tạo báo cáo")
        # 4. Chuẩn hóa
        self.normalize()
        # 5. Nháp nội bộ
        self.parts: dict[int, str] = {}
        self.write_parts(list(range(2, 9)), 50, 66)
        self.write_parts([1, 9], 66, 70)
        self.write_front()
        # 6. Kiểm định
        self.progress("validating", 74, "Kiểm định bản nháp")
        cur = self.assess(None, None)
        best = cur
        self.rounds.append(self._round_record(0, cur, None, {}, "Bản nháp"))
        # 7. Sửa
        stop = "Bản nháp đạt chuẩn, không cần sửa" if cur["verdict"] == "passed" else ""
        for n in range(1, cfg_rounds(self.cfg) + 1):
            if best["verdict"] == "passed":
                break
            try:
                self.meter.check(REPAIR_SHARE)
                new, info = self.repair(n, cur)
            except base.BudgetExceeded as e:
                stop = f"Dừng sửa: {e}"
                self.limits.append(stop)
                break
            self.rounds.append(self._round_record(n, new, cur, info, "Vòng sửa"))
            progressed = info["new_evidence"] or len(new["gate"].issues) < len(cur["gate"].issues) or new["total"] > cur["total"]
            cur = new
            if (cur["verdict"] == "passed", -len(cur["criticals"]), cur["total"]) >= (best["verdict"] == "passed", -len(best["criticals"]), best["total"]):
                best = cur
            if not progressed:
                stop = "Dừng: vòng vừa rồi không có bằng chứng mới hoặc cải thiện nào"
                break
        self.stop_reason = stop or ("Đạt chuẩn" if best["verdict"] == "passed" else f"Hết {cfg_rounds(self.cfg)} vòng sửa")
        if self.rounds:
            self.rounds[-1]["stop_reason"] = self.stop_reason
        # 8. Xuất bản
        return self.publish(best)

    # --- ngữ cảnh chung ---
    def when(self) -> str:
        wd = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật")[self.day.weekday()]
        return (
            f"Ngày báo cáo: {self.day.isoformat()} ({wd}, múi giờ {self.cfg.timezone})\nThời điểm chốt dữ liệu: {to_local(self.cutoff, self.cfg.timezone)}\n"
            f"Phiên hoàn tất gần nhất: {self.ledger.session.isoformat()} (không dùng dữ liệu trong phiên hoặc tương lai)"
        )

    def _load_previous(self) -> None:
        """Phân biệt bản ĐẠT gần nhất với bản phát hành gần nhất (có thể KHÔNG ĐẠT)."""
        ok, last = self.db.latest_success(), self.db.latest_report()
        src = last or ok
        self.prev_rows = {r["code"]: r for r in (self.db.get_data(src["run_id"], "handoff", {}) if src else {}).get("rows", [])}
        if not src:
            self.previous_note = "Chưa có báo cáo trước trong hệ thống; dùng sổ 11 mã dự phòng của đặc tả."
            self.previous_text = self.previous_note + "\n" + "\n".join(f"{c}: {t}" for c, t in self.spec.codes.items())
            return
        self.previous_note = f"Bản phát hành gần nhất: {src['report_date']} bản {src['revision']} ({'ĐẠT' if src['outcome'] == 'passed' else 'KHÔNG ĐẠT'}, {src['score']}/30). " + (
            f"Bản ĐẠT gần nhất: {ok['report_date']}." if ok else "Chưa có bản ĐẠT nào."
        )
        base_rep = ok or src
        tail = gates.split_parts(src["markdown"]).get(10, "")
        head = gates.split_parts(base_rep["markdown"]).get(0, "")
        self.previous_text = f"{self.previous_note}\nSố liệu cũ KHÔNG được dùng làm dữ liệu mới.\n\n{head}\n\n{tail}"

    def _save_usage(self) -> None:
        self.db.update_run(self.rid, usage=dumps(self.meter.total), cost_usd=self.meter.cost())

    # --- nghiên cứu ---
    def _research_all(
        self, todo: list[str], done: list[str], round_no: int = 0, repairs: dict[str, str] | None = None, lo: int = 10, hi: int = 45, share: float = RESEARCH_SHARE
    ) -> list[str]:
        added: list[str] = []
        errors: list[Exception] = []
        status = "repairing" if round_no else "researching"
        finished = 0
        self.progress(status, lo, f"Nghiên cứu {len(todo)} mô-đun")

        def one(key: str) -> tuple[str, list[str]]:
            if self.cancelled():
                return key, []
            self.meter.check(share)
            return key, self.research(key, round_no, (repairs or {}).get(key, ""))

        with ThreadPoolExecutor(max(1, self.cfg.research_concurrency)) as pool:
            futures = {k: pool.submit(one, k) for k in todo}
            for key, fut in futures.items():
                try:
                    added += fut.result()[1]
                    done.append(key)
                except base.ProviderError as e:
                    errors.append(e)
                    why = f"Mô-đun {MODULES[key].title} chưa hoàn thành" + (f" ở vòng {round_no}" if round_no else "") + f": {REDACTOR.clean(str(e))}"
                    self.limits.append(why)
                    log.warning(why)
                finished += 1
                self._save_usage()
                if not round_no:
                    self.db.put_data(self.rid, "checkpoint", {"ledger": self.ledger.dump(), "plan": self.plan, "done": done, "usage": self.meter.total})
                self.progress(status, lo + (hi - lo) * finished // max(1, len(todo)), f"Xong {finished}/{len(todo)}: {MODULES[key].title}")
        if todo and len(errors) == len(todo) and not round_no:
            raise errors[0]
        return added

    def research(self, key: str, round_no: int, repair: str) -> list[str]:
        m = MODULES[key]
        res = self.provider.research(self.spec.text, P.RESEARCHER, P.research_prompt(m, self.when(), self.plan.get(key, {}), repair))
        used = self.ledger.add_sources(res.sources)
        log.info("Mô-đun %s vòng %d: %d nguồn, mã yêu cầu %s", key, round_no, len(used), res.provider_request_id)
        if not used:
            self.limits.append(f"Mô-đun {m.title}: không có nguồn kiểm tra được trong vòng {round_no}")
            return []
        listing = "\n".join(f"{s['id']} | {s['title'][:120]} | {s['url']} | {s['published_at']}" + (" | KHẢ NGHI, không dùng" if s["suspicious"] else "") for s in used.values())
        data = self.provider.structured(
            self.spec.text, P.EXTRACTOR, P.extract_prompt(m, self.when(), res.content, listing), P.extract_schema(key), f"extract:{key}"
        ).structured_data
        self.ledger.add_missing(key, data.get("missing", []), round_no)
        return self.ledger.add_evidence(key, data.get("evidence", []), round_no)

    def normalize(self) -> None:
        self.progress("normalizing", 47, "Đối chiếu số với trang nguồn, xử lý xung đột")
        stats = self.ledger.verify_pages(self.o.fetch)
        self.ledger.settle_session()
        self.ledger.resolve()
        self.calc = self.compute()
        log.info("Đối chiếu trang: %s; xung đột: %d", stats, len(self.ledger.conflicts))

    def compute(self) -> dict[str, Any]:
        b = {k: self.ledger.best(k) for k in DATA if DATA[k].numeric}
        prices = {t: b[f"{t.lower()}_close"]["value_number"] for t in ("ACB", "HPG") if b[f"{t.lower()}_close"]}
        ratios = []
        for t in prices:
            for label, k, fn in (("P/E bốn quý", "eps_ttm", calc.pe), ("P/B", "bvps", calc.pb)):
                e = b[f"{t.lower()}_{k}"]
                if e:
                    ratios.append(
                        {"ticker": t, "label": label, "value": round(fn(prices[t], e["value_number"]), 2), "sources": [b[f"{t.lower()}_close"]["source_id"], e["source_id"]]}
                    )
        return {"best": b, "portfolio": calc.portfolio(self.positions, prices), "ratios": ratios, "gold": calc.gold_premium(b["gold_world"], b["sjc_sell"], b["usdvnd_bank_sell"])}

    def calc_numbers(self) -> set[float]:
        """Các số báo cáo được phép dùng mà không cần trích dẫn: giá vốn trong đặc tả và kết quả do mã tính."""
        out: set[float] = set()
        for text in (self.price_table(), self.portfolio_table()):
            for m in TOKEN.finditer(re.sub(r"\[S\d+\]", "", text)):
                out |= readings(m.group())
        for p in self.positions:
            out |= {float(p.qty), float(p.cost_price), float(p.cost_total)}
        return out | {float(sum(p.cost_total for p in self.positions))}

    # --- bảng do mã dựng ---
    def price_table(self) -> str:
        rows = []
        for k, e in self.calc["best"].items():
            if e and DATA[k].module == "hedge":
                digits = 2 if DATA[k].hi <= 30000 else 0
                rows.append(
                    [DATA[k].label, f"{vn(e['value_number'], digits)} {DATA[k].unit}", e["event_date"], e["period"] or e["notes"][:80] or "Không ghi kỳ", f"[{e['source_id']}]"]
                )
        out = table(["Tài sản", "Giá trị", "Ngày dữ liệu", "Loại giá/kỳ hạn", "Nguồn"], rows) if rows else ""
        g = self.calc["gold"]
        if g:
            out += (
                f"\n\nVàng thế giới quy đổi một lượng ngày {g['date']}: {vn(g['converted'])} đồng, dùng tỷ giá ngân hàng bán; SJC bán ra cao hơn "
                f"{vn(g['premium'])} đồng ({vn(g['pct'], 2)}%), chưa gồm thuế và phí " + " ".join(f"[{s}]" for s in dict.fromkeys(g["sources"])) + "."
            )
        elif rows:
            out += "\n\nKhông tính mức lệch giữa SJC và giá thế giới vì ba giá thành phần không cùng ngày dữ liệu hoặc còn thiếu."
        return out

    def portfolio_table(self) -> str:
        pf, b = self.calc["portfolio"], self.calc["best"]
        out = ""
        if pf:
            rows = [
                [
                    r["ticker"],
                    vn(r["qty"]),
                    vn(r["cost_price"]),
                    f"{vn(r['price'])} ({b[r['ticker'].lower() + '_close']['event_date']})",
                    vn(r["value"]),
                    vn(r["pnl"]),
                    f"{vn(r['pct'], 2)}%",
                    f"[{b[r['ticker'].lower() + '_close']['source_id']}]",
                ]
                for r in pf["rows"]
            ]
            rows.append(["Tổng", "Hai mã", f"Vốn {vn(pf['cost'])}", "Theo phiên trên", vn(pf["value"]), vn(pf["pnl"]), f"{vn(pf['pct'], 2)}%", "Tính từ hai hàng trên"])
            out = table(["Mã", "Số lượng", "Giá vốn (đồng)", "Giá đóng cửa (đồng)", "Giá trị (đồng)", "Lãi/lỗ (đồng)", "Lãi/lỗ", "Nguồn"], rows)
            out += "\n\nChưa gồm phí, thuế và quyền phát sinh nếu chưa được xác minh trong mục quyền bên dưới."
        if self.calc["ratios"]:
            out += "\n\n" + table(
                ["Mã", "Chỉ tiêu (mã tính)", "Giá trị", "Nguồn"],
                [[r["ticker"], r["label"], f"{vn(r['value'], 2)} lần", " ".join(f"[{s}]" for s in dict.fromkeys(r["sources"]))] for r in self.calc["ratios"]],
            )
        return out

    def evidence_text(self, modules: tuple[str, ...]) -> str:
        lines = []
        for e in self.ledger.evidence:
            if e["module"] not in modules:
                continue
            flag = " | SỐ CHƯA ĐỐI CHIẾU" if e["support"] == "not_found" else ""
            conf = f" | XUNG ĐỘT {e['conflict_group']}" if e["conflict_group"] else ""
            lines.append(
                f"[{e['source_id']}] {e['subject']} {e['claim']} | {e['value']} {e['unit']} | kỳ {e['period']} | ngày {e['event_date']} | "
                f"{e['freshness']} | {e['source_type']} | tin cậy {e['confidence']} | {e['notes']}{flag}{conf}"
            )
        miss = [
            f"- {r['label']}: {r['reason']}; đã thử: " + "; ".join(f"{a['direction']} {a['method']}: {a['result']}" for a in r["attempts"])
            for k, r in self.ledger.missing.items()
            if r["module"] in modules and self.ledger.best(k) is None
        ]
        conf_lines = [
            f"- {c['label']}: "
            + "; ".join(f"{v['value']:g} ({', '.join(v['sources'])})" for v in c["values"])
            + (" => " + c["explanation"] if c["resolved"] else " => CHƯA giải quyết, phải nêu cả hai số")
            for c in self.ledger.conflicts
            if DATA[c["data_key"]].module in modules
        ]
        return (
            "<so_bang_chung>\n"
            + "\n".join(lines)
            + "\n</so_bang_chung>\n\n<du_lieu_thieu>\n"
            + "\n".join(miss)
            + "\n</du_lieu_thieu>\n\n<xung_dot>\n"
            + "\n".join(conf_lines)
            + "\n</xung_dot>"
        )

    # --- soạn ---
    def write_parts(self, parts: list[int], lo: int, hi: int, issues: dict[int, str] | None = None, status: str = "drafting") -> None:
        self.progress(status, lo, "Soạn phần " + ", ".join(map(str, parts)))

        def one(n: int) -> tuple[int, str]:
            prefix = {4: self.price_table(), 6: self.portfolio_table()}.get(n, "")
            body = [self.when(), f"PHẦN CẦN VIẾT: {n}. {self.part_titles[n]}", f"Tối thiểu {gates.MIN_WORDS[n]} từ, tối thiểu {gates.MIN_SOURCES.get(n, 1)} nguồn khác nhau."]
            if n == 2:
                body.append("Phải có nguyên văn ba cụm: " + "; ".join(gates.MARKET_PHRASES))
            if n == 3:
                body.append(f"Phải có tiểu mục nguyên văn: ### {gates.HOTSPOT}. Cập nhật hồ sơ giáo dục nước ngoài theo mục 18.")
            if n == 6:
                body.append("Có ACB và HPG; chỉ tiêu không phù hợp với ngân hàng ghi rõ Không áp dụng.")
            if n == 8:
                body.append(
                    "Phải có nguyên văn các tiểu mục: "
                    + "; ".join(gates.HANOI_HEADINGS)
                    + ". Phải có MỘT bảng ma trận 3 đến 5 dự án, mỗi dự án một hàng, từ 5 cột trở lên, không ô trống."
                )
            if n == 9:
                body.append("Dùng nguyên văn các nhãn: " + "; ".join(gates.PART9))
            if prefix:
                body.append("BẢNG TÍNH SẴN sau đây đã được mã chèn vào đầu phần, đừng chép lại:\n" + prefix)
            elif n in (1, 9):
                body.append("BẢNG TÍNH SẴN:\n" + self.price_table() + "\n\n" + self.portfolio_table())
            if n in (1, 9):
                body.append("CÁC PHẦN ĐÃ SOẠN (tổng hợp nhất quán, không chép nguyên văn):\n" + "\n\n".join(self.parts[i] for i in range(2, 9) if i in self.parts))
            else:
                body.append(self.evidence_text(PART_MODULES[n]))
            if issues:
                body.append("BẢN HIỆN TẠI:\n" + self.parts.get(n, "") + "\n\nLỖI PHẢI SỬA (viết lại toàn bộ phần này):\n" + issues.get(n, "Cập nhật theo bằng chứng mới."))
            text = tidy(self.provider.write(self.spec.text, P.WRITER, "\n\n".join(body)).content)
            return n, f"{prefix}\n\n{text}".strip()

        with ThreadPoolExecutor(max(1, self.cfg.research_concurrency)) as pool:
            for n, text in pool.map(one, parts):
                self.parts[n] = text
        self._save_usage()
        self.progress(status, hi, "Đã soạn phần " + ", ".join(map(str, parts)))

    def write_front(self, issues: str = "") -> None:
        prompt = "\n\n".join(
            [
                self.when(),
                "Viết phần đầu bản tin: thesis (luận đề trung tâm, 120 đến 250 từ, có mã nguồn [S###] khi nêu số), allocation (bảng phân bổ, bắt buộc "
                "có Tiền mặt, ACB, HPG, Chứng khoán Việt Nam) và changes (những thay đổi thực sự so với kỳ trước).",
                "<ky_truoc>\n" + self.previous_text + "\n</ky_truoc>",
                "CÁC PHẦN ĐÃ SOẠN:\n" + "\n\n".join(self.parts[i] for i in sorted(self.parts)),
                ("LỖI PHẢI SỬA:\n" + issues) if issues else "",
            ]
        )
        f = self.provider.structured(self.spec.text, P.WRITER, prompt, P.FRONT_SCHEMA, "front").structured_data
        self.front = "\n\n".join(
            [
                "## LUẬN ĐỀ TRUNG TÂM CỦA NGÀY",
                tidy(f["thesis"]),
                "## QUYẾT ĐỊNH PHÂN BỔ VỐN TRUNG TÂM",
                table(
                    ["Tài sản/chủ đề", "Quan điểm", "Điều kiện thay đổi", "Mức độ tin cậy"],
                    [[tidy(r[k]) for k in ("asset", "view", "change_condition", "confidence")] for r in f["allocation"]],
                ),
                f"**Thời điểm chốt dữ liệu:** {to_local(self.cutoff, self.cfg.timezone)} ({self.cfg.timezone})",
                f"**Phiên giao dịch sử dụng:** {self.ledger.session:%d/%m/%Y}",
                "### Thay đổi so với kỳ trước",
                tidy(f["changes"]),
                f"**Truy xuất kỳ trước:** {self.previous_note}",
            ]
        )

    def assemble(self, tail: str) -> str:
        parts = "\n\n".join(f"# PHẦN {n}. {self.part_titles[n]}\n\n{self.parts[n]}" for n in range(1, 10))
        return f"{gates.opening(self.day)}\n\n{self.front}\n\n{parts}\n\n{tail}\n\n{gates.closing(self.day)}\n"

    # --- kiểm định ---
    def assess(self, previous: dict[str, Any] | None, new_modules: set[str] | None) -> dict[str, Any]:
        stub = "\n\n".join(["# TỰ ĐÁNH GIÁ CHẤT LƯỢNG", "# ĐỐI CHIẾU HANDOFF KỲ TRƯỚC", " ".join(spec_mod.HANDOFF_CODES), "# HANDOFF BẮT BUỘC CHO KỲ TIẾP THEO"])
        md = self.assemble(stub)
        g = gates.evaluate(md, self.day, self.ledger, self.calc, self.calc_numbers())
        body = md.split("# TỰ ĐÁNH GIÁ CHẤT LƯỢNG")[0]
        found = "\n".join(f"- [{i.severity}] {i.message}" for i in g.issues) or "- Không có"
        rv = self.provider.structured(
            self.spec.text,
            P.REVIEWER,
            f"{self.when()}\n\n{self.evidence_text(tuple(MODULES))}\n\nLỖI MÃ ĐÃ PHÁT HIỆN:\n{found}\n\n<ban_nhap>\n{body}\n</ban_nhap>\n\n"
            "Chấm đủ 10 tiêu chí và liệt kê lỗi. Bảng tự đánh giá và HANDOFF do mã dựng sau, không trừ điểm vì chưa có.",
            P.REVIEW_SCHEMA,
            "review",
        ).structured_data
        raw = {int(s["criterion"]): int(s["score"]) for s in rv.get("scores", [])}
        for n, i in enumerate(rv.get("issues", [])):
            g.issues.append(
                gates.Issue(
                    f"review{n}",
                    i["severity"],
                    i["message"],
                    i["criterion"] if 1 <= i["criterion"] <= 10 else 1,
                    i["part"] if 0 <= i["part"] <= 9 else 0,
                    "" if i["module"] == "none" else i["module"],
                    gate="review",
                    source="reviewer",
                    root_cause=i["root_cause"],
                    method=i["method"],
                )
            )
        improved: set[int] | None = None
        if previous is not None:
            improved = {c for m in new_modules or set() for c in (*MODULES[m].criteria, 1, 3, 4, 10)}
            before = {i.id for i in previous["gate"].issues if i.source == "code"}
            now = {i.id for i in g.issues if i.source == "code"}
            improved |= {i.criterion for i in previous["gate"].issues if i.id in before - now}
        scores = gates.final_scores(raw, g, previous["scores"] if previous else None, improved)
        crit = g.critical
        return {
            "scores": scores,
            "total": sum(scores.values()),
            "gate": g,
            "criticals": crit,
            "verdict": gates.verdict(scores, len(crit)),
            "parts": dict(self.parts),
            "front": self.front,
            "reasons": {int(s["criterion"]): s["reason"] for s in rv.get("scores", [])},
        }

    def _round_record(self, n: int, cur: dict[str, Any], prev: dict[str, Any] | None, info: dict[str, Any], label: str) -> dict[str, Any]:
        left = [asdict(i) for i in cur["gate"].issues]
        ids = {i["id"] for i in left if i["source"] == "code"}
        fixed = [i.message for i in prev["gate"].issues if i.source == "code" and i.id not in ids] if prev else []
        rec = {
            "round": n,
            "label": label,
            "score_before": prev["total"] if prev else None,
            "score_after": cur["total"],
            "scores": cur["scores"],
            "fixed": fixed,
            "new_evidence": info.get("new_evidence", []),
            "rewritten": info.get("rewritten", []),
            "remaining": left,
            "criticals": len(cur["criticals"]),
            "stop_reason": "",
        }
        self.db.put_data(self.rid, "rounds", [*self.rounds, rec])
        self.db.update_run(self.rid, rounds=n, score=cur["total"])
        return rec

    def repair(self, n: int, cur: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        self.progress("repairing", 74 + n * 5, f"Vòng sửa {n}")
        issues = [i for i in cur["gate"].issues if i.severity in ("critical", "major")] or cur["gate"].issues
        if not issues:  # dưới chuẩn mà không nêu lỗi cụ thể: sửa tiêu chí thấp điểm
            issues = [
                gates.Issue(f"low{c}", "major", f"Tiêu chí {c} chỉ đạt {s}/3: {cur['reasons'].get(c, '')}", c, next((p for p, x in gates.PART_CRITERION.items() if x == c), 0))
                for c, s in cur["scores"].items()
                if s < 3
            ]
            for i in issues:
                i.module = gates.PART_MODULE.get(i.part, "")
        repairs: dict[str, str] = {}
        for m in MODULES:
            mine = [i for i in issues if i.module == m]
            if mine:
                tried = [f"{a['direction']}: {a['method']}" for r in self.ledger.missing.values() if r["module"] == m for a in r["attempts"]]
                repairs[m] = "\n".join(
                    f"- ({i.code}) {i.message}. Nguyên nhân: {i.root_cause or 'chưa rõ'}. Phương pháp mới: {i.method or 'đổi nguồn, từ khóa, ngôn ngữ'}" for i in mine
                ) + ("\nĐã thử, không lặp lại:\n" + "\n".join(tried) if tried else "")
        had = len(self.ledger.evidence)
        added = self._research_all(list(repairs), [], n, repairs, 74 + n * 5, 76 + n * 5, REPAIR_SHARE) if repairs else []
        self.normalize()
        mods = {e["module"] for e in self.ledger.evidence[had:] if e["support"] != "not_found"}
        parts = {i.part for i in issues if 1 <= i.part <= 9} | {p for p, ms in PART_MODULES.items() if p not in (1, 9) and mods & set(ms)}
        texts = {p: "\n".join(f"- {i.message} {i.method}" for i in issues if i.part == p) for p in parts}
        body = sorted(p for p in parts if p not in (1, 9))
        if body:
            self.write_parts(body, 76 + n * 5, 77 + n * 5, {p: texts.get(p) or "Cập nhật theo bằng chứng mới." for p in body}, "repairing")
        # Luận đề, phân bổ vốn và kết luận luôn được cập nhật theo phần vừa sửa.
        self.write_parts([1, 9], 77 + n * 5, 78 + n * 5, {p: texts.get(p) or "Đồng bộ với các phần vừa sửa." for p in (1, 9)}, "repairing")
        self.write_front("\n".join(f"- {i.message}" for i in issues if i.part == 0))
        self.progress("validating", 78 + n * 5, f"Kiểm định lại sau vòng {n}")
        return self.assess(cur, mods), {"new_evidence": added, "rewritten": [0, 1, *body, 9]}

    # --- xuất bản ---
    def _handoff_rows(self, best: dict[str, Any]) -> list[dict[str, Any]]:
        issues = best["gate"].issues
        by_code = {c: [i for i in issues if i.code == c and i.severity != "minor"] for c in spec_mod.HANDOFF_CODES}
        listing = "\n".join(f"{c}: {t}\n  Lỗi còn: " + ("; ".join(i.message for i in by_code[c]) or "không") for c, t in self.spec.codes.items())
        res = self.provider.structured(
            self.spec.text,
            P.REVIEWER,
            f"{self.when()}\n\nĐối chiếu 11 mã theo mục 25, 26, 27. Trả về đúng một hàng cho mỗi mã.\n{listing}\n\n<ky_truoc>\n{self.previous_text}\n</ky_truoc>\n\n"
            f"<ket_qua>\n{self.evidence_text(tuple(MODULES))}\n</ket_qua>",
            P.HANDOFF_SCHEMA,
            "handoff",
        ).structured_data
        got = {r["code"]: r for r in res.get("rows", [])}
        rows = []
        for c, desc in self.spec.codes.items():
            blank = dict.fromkeys(("evidence", "remaining", "decision", "problem", "why", "needed", "action", "criteria", "part"), "Theo sổ mã trong đặc tả")
            r = {**blank, "status": OPEN, **{k: tidy(str(v)) for k, v in got.get(c, {}).items()}, "code": c}
            if by_code[c] and r["status"] == DONE:  # mã còn lỗi thì không được đóng
                r["status"], r["decision"] = PARTIAL, "Chuyển tiếp vì còn lỗi: " + "; ".join(i.message for i in by_code[c])[:300]
            m = re.search(rf"^## {c}, (.+)$", self.spec.text, re.M)
            prio = m.group(1).strip() if m and m.group(1).strip() in PRIORITIES else "CAO"
            old = self.prev_rows.get(c)
            r["repeat"] = (old.get("repeat", 0) + 1) if old and old["status"] != DONE and by_code[c] else 0
            if r["repeat"]:  # lỗi lặp qua hai kỳ: tăng ưu tiên
                prio = PRIORITIES[min(3, PRIORITIES.index(prio) + 1)]
            if c == AI_CODE:
                r.update(
                    status=OPEN,
                    decision="Bảo lưu lịch sử, ngoại lệ phạm vi; không tính là đã nghiên cứu",
                    remaining="Chỉ kích hoạt khi có tác động tài chính hoặc chính sách trực tiếp",
                )
            r.update(priority=prio, description=desc)
            rows.append(r)
        return rows

    def _quality(self, best: dict[str, Any]) -> str:
        head = ["Tiêu chí", "Điểm bản nháp", *(f"Điểm sau vòng {r['round']}" for r in self.rounds[1:]), "Điểm cuối", "Căn cứ", "Mã HANDOFF"]
        rows = [
            [f"{c}. {gates.CRITERIA[c - 1]}", *(r["scores"][c] for r in self.rounds), best["scores"][c], tidy(best["reasons"].get(c, "Kiểm tra bằng mã")), gates.CRITERION_CODE[c]]
            for c in range(1, 11)
        ]
        rows.append(["**Tổng**", *(r["score_after"] for r in self.rounds), best["total"], "Tổng 10 tiêu chí", "Toàn bộ"])
        fixed = [f"Vòng {r['round']}: {m}" for r in self.rounds for m in r["fixed"]]
        news = sum(len(r["new_evidence"]) for r in self.rounds)
        crit = "; ".join(i.message for i in best["criticals"]) or "Không"
        lim = "; ".join(dict.fromkeys([*self.limits, *(f"{r['label']}: {r['reason']}" for k, r in self.ledger.missing.items() if self.ledger.proven_missing(k))])) or "Không"
        return "\n\n".join(
            [
                "# TỰ ĐÁNH GIÁ CHẤT LƯỢNG",
                table(head, rows),
                f"**Số vòng sửa thực tế:** {len(self.rounds) - 1}",
                f"**Trạng thái:** {'ĐẠT' if best['verdict'] == 'passed' else 'KHÔNG ĐẠT'}",
                f"**Lý do dừng:** {tidy(self.stop_reason)}",
                f"**Lỗi đã sửa:** {tidy('; '.join(fixed)) or 'Không'}",
                f"**Bằng chứng mới trong các vòng sửa:** {news}",
                f"**Lỗi trọng yếu còn tồn:** {tidy(crit)}",
                f"**Giới hạn nguồn đã chứng minh:** {tidy(lim)}",
            ]
        )

    def publish(self, best: dict[str, Any]) -> dict[str, Any]:
        self.progress("publishing", 95, "Dựng bản cuối")
        self.parts, self.front = best["parts"], best["front"]
        if len(self.rounds) == 1 and best["verdict"] != "passed":  # mục 23.1: dưới chuẩn mà không có vòng sửa
            best["scores"][10] = 0
            best["total"] = sum(best["scores"].values())
        rows = self._handoff_rows(best)
        tail = "\n\n".join(
            [
                self._quality(best),
                "# ĐỐI CHIẾU HANDOFF KỲ TRƯỚC",
                table(
                    ["Mã", "Trạng thái", "Bằng chứng đã xử lý", "Phần còn thiếu", "Quyết định đóng/chuyển tiếp"],
                    [[r["code"], r["status"], r["evidence"], r["remaining"], r["decision"]] for r in rows],
                ),
                "# HANDOFF BẮT BUỘC CHO KỲ TIẾP THEO",
                table(
                    [
                        "Mã",
                        "Vấn đề chưa đạt",
                        "Vì sao quan trọng",
                        "Dữ liệu/nguồn cần bổ sung",
                        "Hành động xác minh cụ thể",
                        "Tiêu chí hoàn thành",
                        "Ưu tiên",
                        "Phần liên quan",
                        "Trạng thái",
                    ],
                    [[r["code"], r["problem"], r["why"], r["needed"], r["action"], r["criteria"], r["priority"], r["part"], r["status"]] for r in rows if r["status"] != DONE],
                ),
            ]
        )
        md = self.assemble(tail)
        # Bản cuối phải qua lại cổng: phần đuôi vừa dựng cũng là nội dung báo cáo.
        g = gates.evaluate(md, self.day, self.ledger, self.calc, self.calc_numbers())
        known = {i.id for i in best["gate"].issues}
        late = [i for i in g.critical if i.id not in known]
        outcome = gates.verdict(best["scores"], len(best["criticals"]) + len(late))
        if late:
            best["gate"].issues += late
            log.warning("Lỗi trọng yếu ở bản dựng cuối: %s", "; ".join(i.message for i in late))
            if best["verdict"] == "passed":
                best["verdict"] = "not_passed"
                md = md.replace("**Trạng thái:** ĐẠT", "**Trạng thái:** KHÔNG ĐẠT", 1)
        sources = self.ledger.public_sources()
        urls = {s["id"]: s["url"] for s in sources}
        linked = gates.CITE.sub(lambda m: f"[{m.group(1)}](<{urls[m.group(1)]}>)" if m.group(1) in urls else m.group(), md)
        evidence = {
            "evidence": self.ledger.evidence,
            "missing": [{**r, "proven": self.ledger.proven_missing(k), "resolved": bool(self.ledger.candidates(k))} for k, r in self.ledger.missing.items()],
            "conflicts": self.ledger.conflicts,
            "rejected": self.ledger.rejected,
        }
        validation = {
            "outcome": outcome,
            "score": best["total"],
            "scores": best["scores"],
            "reasons": best["reasons"],
            "caps": best["gate"].caps,
            "issues": [asdict(i) for i in best["gate"].issues],
            "rounds": self.rounds,
            "stop_reason": self.stop_reason,
            "limits": self.limits,
        }
        is_test = self.provider.name == "mock"
        meta = {
            "report_date": self.day.isoformat(),
            "run_id": self.rid,
            "provider": self.provider.name,
            "model": self.provider.model,
            "is_test": is_test,
            "spec_sha256": self.spec.sha256,
            "spec_version": self.spec.version,
            "cutoff_utc": self.cutoff,
            "timezone": self.cfg.timezone,
            "session": self.ledger.session.isoformat(),
            "usage": self.meter.total,
            "cost_usd": self.meter.cost(),
            "outcome": outcome,
            "score": best["total"],
        }
        for kind, val in (
            ("sources", sources),
            ("evidence", evidence),
            ("validation", validation),
            ("handoff", {"rows": rows}),
            ("calc", {k: self.calc[k] for k in ("portfolio", "ratios", "gold")}),
        ):
            self.db.put_data(self.rid, kind, val)
        self.progress("publishing", 98, "Ghi báo cáo")
        self.db.publish(
            self.rid,
            self.day.isoformat(),
            outcome,
            best["total"],
            {
                "report.md": linked,
                "report.html": render_report(linked, standalone=True),
                "metadata.json": dumps(meta, indent=2),
                "sources.json": dumps(sources, indent=2),
                "evidence.json": dumps(evidence, indent=2),
                "validation.json": dumps(validation, indent=2),
            },
            is_test,
        )
        self.db.put_data(self.rid, "checkpoint", {})
        err = "" if outcome == "passed" else f"Bản tin KHÔNG ĐẠT {best['total']}/30: " + ("; ".join(i.message for i in best["gate"].critical[:3]) or "điểm dưới 27")
        return {"outcome": outcome, "score": best["total"], "rounds": len(self.rounds) - 1, "error": err}


def cfg_rounds(cfg: Config) -> int:
    return max(0, min(3, cfg.max_repair_rounds))
