"""Provider giả để kiểm thử luồng, không gọi mạng. Báo cáo tạo ra luôn mang cờ is_test, không tính là bản thật."""

from __future__ import annotations

import re
from typing import Any

from ..config import Config
from ..research.modules import keys_for
from ..spec import HANDOFF_CODES
from .base import Meter, ProviderError, RawSource, Result

VALUES = {
    "vn_index": 1712.35,
    "vn30": 1955.2,
    "acb_close": 23450,
    "hpg_close": 26800,
    "gold_world": 4321.5,
    "sjc_buy": 151200000,
    "sjc_sell": 153200000,
    "usdvnd_central": 25120,
    "usdvnd_bank_buy": 26110,
    "usdvnd_bank_sell": 26380,
    "brent": 63.27,
    "wti": 59.84,
    "ust2y": 3.52,
    "ust10y": 4.13,
    "acb_eps_ttm": 3400,
    "acb_bvps": 18500,
    "hpg_eps_ttm": 2100,
    "hpg_bvps": 17200,
}
FILL = (
    "Diễn biến này được trình bày theo chuỗi sự kiện, kênh truyền dẫn, tác động trực tiếp, tác động bậc hai, nhóm hưởng lợi, "
    "nhóm chịu chi phí và dữ liệu xác nhận tiếp theo; kết luận chỉ có điều kiện và sẽ thay đổi nếu bằng chứng mới trái ngược. "
)


class MockProvider:
    name = "mock"

    def __init__(self, cfg: Config, meter: Meter) -> None:
        self.meter, self.model = meter, cfg.effective_model()
        self.scenario = "ok"  # ok | no_sources | network | weak
        self.calls: list[str] = []

    def _tick(self, name: str) -> None:
        self.meter.check()
        self.calls.append(name)
        if self.scenario == "network":
            raise ProviderError("Không kết nối được (mô phỏng)", retryable=True)
        self.meter.add({"requests": 1, "input_tokens": 1000, "output_tokens": 500})

    def research(self, spec: str, role: str, prompt: str) -> Result:
        self._tick("research")
        if self.scenario == "no_sources":
            return Result("Không có nguồn nào.", provider_request_id="mock")
        title = re.search(r"MÔ-ĐUN: (.+)", prompt).group(1)
        body = f"{title}. " + " ".join(f"{v:.10g}" for v in VALUES.values())
        srcs = [RawSource(f"https://nguon{i}.example.com/{len(title) * 37 + sum(map(ord, title)) % 997}", f"{title} {i}", "", [], f"Trang {i}: {body}") for i in range(1, 5)]
        return Result(body, {}, srcs, {}, "mock")

    def structured(self, spec: str, role: str, prompt: str, schema: dict[str, Any], name: str) -> Result:
        self._tick(name)
        return Result("", getattr(self, "_" + name.split(":")[0])(prompt), provider_request_id="mock")

    def _plan(self, prompt: str) -> dict[str, Any]:
        return {"modules": []}

    def _extract(self, prompt: str) -> dict[str, Any]:
        module = re.search(r"Mô-đun (\w+):", prompt).group(1)
        sids = re.findall(r"^(S\d{3}) \|", prompt, re.M)
        day = re.search(r"Ngày báo cáo: (\S+)", prompt).group(1)
        session = re.search(r"Phiên hoàn tất gần nhất: (\S+)", prompt).group(1)
        ev = []
        for k in keys_for(module):
            if self.scenario == "weak" and k.key == "hpg_close":
                continue
            for n, sid in enumerate(sids[:3] if k.key != "hanoi_project" else (sids * 2)[:4]):
                v = VALUES.get(k.key)
                ev.append(
                    {
                        "data_key": k.key,
                        "subject": f"Dự án số {n + 1}" if k.key == "hanoi_project" else "",
                        "claim": f"{k.label} theo nguồn thứ {n + 1}",
                        "value": "" if v is None else f"{v:.10g}",
                        "value_number": "" if v is None else f"{v:.10g}",
                        "unit": k.unit,
                        "period": "",
                        "published_at": day,
                        "event_date": session if k.freshness == "session" else day,
                        "source_id": sid,
                        "confidence": "high",
                        "notes": "",
                    }
                )
        miss = [
            {
                "data_key": "hpg_close",
                "reason": "mô phỏng",
                "impact": "không tính được danh mục",
                "attempts": [{"direction": d, "method": f"cách {d}", "result": "không có"} for d in "ABC"],
            }
        ]
        return {"evidence": ev, "missing": miss if self.scenario == "weak" and module == "stocks" else []}

    def _front(self, prompt: str) -> dict[str, Any]:
        rows = [
            {"asset": a, "view": "Giữ có điều kiện", "change_condition": "Khi bằng chứng mới trái ngược", "confidence": "Trung bình"}
            for a in ("Tiền mặt", "ACB", "HPG", "Chứng khoán Việt Nam", "Vàng", "Hạ tầng Hà Nội")
        ]
        return {"thesis": "BÁO CÁO KIỂM THỬ, dữ liệu mô phỏng. " + FILL, "allocation": rows, "changes": "Kỳ mô phỏng, chưa có thay đổi thật."}

    def _review(self, prompt: str) -> dict[str, Any]:
        return {"scores": [{"criterion": i, "score": 3, "reason": "mô phỏng"} for i in range(1, 11)], "issues": []}

    def _handoff(self, prompt: str) -> dict[str, Any]:
        return {
            "rows": [
                {
                    "code": c,
                    "status": "HOÀN THÀNH MỘT PHẦN",
                    "evidence": "Mô phỏng",
                    "remaining": "Chạy thật",
                    "decision": "Chuyển tiếp",
                    "problem": "Mô phỏng",
                    "why": "Kiểm thử",
                    "needed": "Nguồn thật",
                    "action": "Chạy với API key",
                    "criteria": "Theo đặc tả",
                    "part": "Toàn bộ",
                }
                for c in HANDOFF_CODES
            ]
        }

    def write(self, spec: str, role: str, prompt: str) -> Result:
        self._tick("write")
        n = int(re.search(r"PHẦN CẦN VIẾT: (\d)", prompt).group(1))
        from ..validation.gates import HANOI_HEADINGS, HOTSPOT, MARKET_PHRASES, PART9

        sids = sorted(set(re.findall(r"\b(S\d{3})\b", prompt)))[:6]
        cites = " ".join(f"[{s}]" for s in sids)
        out = [f"### Dữ liệu mô phỏng của phần {n}\n\n{FILL}{cites}\n"]
        if n == 2:
            out += [f"{p} rủi ro mô phỏng, cần kiểm định.\n" for p in MARKET_PHRASES]
        if n == 3:
            out.append(f"### {HOTSPOT}\n\nHồ sơ mô phỏng.\n")
        if n == 6:
            out.append("ACB: EV/EBITDA là Không áp dụng cho ngân hàng. HPG là doanh nghiệp sản xuất.\n")
        if n == 8:
            out += [f"### {h}\n\nKhông tìm thấy cập nhật xác minh mới trong 24 giờ qua.\n" for h in HANOI_HEADINGS]
            out.append(
                "| Dự án | Pháp lý | Vốn | GPMB | Mốc |\n|---|---|---|---|---|\n" + "".join(f"| Dự án số {i} | Quyết định | Ngân sách | Đang làm | Quý sau |\n" for i in (1, 2, 3))
            )
        if n == 9:
            out += [f"### {h}\n\n{FILL}\n" for h in PART9]
        out.append((FILL + "\n\n") * 14)
        return Result("\n".join(out), provider_request_id="mock")
