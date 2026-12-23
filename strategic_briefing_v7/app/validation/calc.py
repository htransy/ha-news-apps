"""Phép tính chuẩn theo mục 13.4 và 14.3 của handoff.md. Mã tính, mô hình không được tính lại."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

GRAM_PER_LUONG = 37.5
GRAM_PER_OZ = 31.1034768
FIXED_HOLIDAYS = {(1, 1), (4, 30), (5, 1), (9, 2)}  # chỉ ngày cố định; Tết, Giỗ Tổ, nghỉ bù khai ở market_holidays
CLOSE_HOUR = 15


class CalcError(ValueError):
    pass


@dataclass(frozen=True)
class Position:
    ticker: str
    qty: int
    cost_price: int
    cost_total: int


def positions_from_spec(text: str) -> list[Position]:
    out = []
    for m in re.finditer(r"^- (\w{3}): ([\d.]+) cổ phiếu, .*?giá vốn ([\d.]+) đồng/cổ phiếu, tổng vốn ([\d.]+) đồng", text, re.M):
        q, p, t = (int(x.replace(".", "")) for x in m.groups()[1:])
        if q * p != t:
            raise CalcError(f"Giá vốn {m.group(1)} trong đặc tả không khớp: {q} x {p} khác {t}")
        out.append(Position(m.group(1), q, p, t))
    if {p.ticker for p in out} < {"ACB", "HPG"}:
        raise CalcError("Đặc tả thiếu dòng danh mục, xem mẫu ở tests/fixtures/spec_sample.md")
    return out


def pnl(qty: float, price: float, cost_total: float) -> dict[str, float]:
    if qty <= 0 or price <= 0 or cost_total <= 0:
        raise CalcError("Số lượng, giá, giá vốn phải dương")
    value = qty * price
    return {"value": value, "pnl": value - cost_total, "pct": (value - cost_total) / cost_total * 100}


def portfolio(positions: list[Position], prices: dict[str, float]) -> dict[str, Any] | None:
    """None nếu thiếu bất kỳ giá nào: không tính tổng nửa vời."""
    if any(p.ticker not in prices for p in positions):
        return None
    rows = [
        {"ticker": p.ticker, "qty": p.qty, "cost_price": p.cost_price, "cost": p.cost_total, "price": prices[p.ticker], **pnl(p.qty, prices[p.ticker], p.cost_total)}
        for p in positions
    ]
    cost, value = sum(r["cost"] for r in rows), sum(r["value"] for r in rows)
    return {"rows": rows, "cost": cost, "value": value, "pnl": value - cost, "pct": (value - cost) / cost * 100}


def _ratio(a: float, b: float, name: str) -> float:
    if b <= 0:
        raise CalcError(f"{name}: mẫu số phải dương")
    return a / b


def pe(price: float, eps_ttm: float) -> float:
    return _ratio(price, eps_ttm, "P/E")


def pb(price: float, bvps: float) -> float:
    return _ratio(price, bvps, "P/B")


def roe(profit: float, equity_begin: float, equity_end: float) -> float:
    return _ratio(profit, (equity_begin + equity_end) / 2, "ROE") * 100


def roa(profit: float, assets_begin: float, assets_end: float) -> float:
    return _ratio(profit, (assets_begin + assets_end) / 2, "ROA") * 100


def _no_bank(is_bank: bool, name: str) -> None:
    if is_bank:
        raise CalcError(f"{name}: Không áp dụng cho ngân hàng")


def net_debt(debt: float, cash: float) -> float:
    return debt - cash


def ev_ebitda(mcap: float, debt: float, cash: float, ebitda: float, minority: float = 0, preferred: float = 0, is_bank: bool = False) -> float:
    _no_bank(is_bank, "EV/EBITDA")
    return _ratio(mcap + debt + minority + preferred - cash, ebitda, "EV/EBITDA")


def net_debt_ebitda(debt: float, cash: float, ebitda: float, is_bank: bool = False) -> float:
    _no_bank(is_bank, "Nợ ròng/EBITDA")
    return _ratio(net_debt(debt, cash), ebitda, "Nợ ròng/EBITDA")


UNITS = {"đồng": 1, "nghìn đồng": 10**3, "triệu đồng": 10**6, "tỷ đồng": 10**9}


def to_dong(value: float, unit: str) -> float:
    if unit not in UNITS:
        raise CalcError(f"Đơn vị không rõ: {unit}")
    return value * UNITS[unit]


def pct_change(new: float, old: float) -> float:
    """Thay đổi tương đối, đơn vị phần trăm."""
    return _ratio(new - old, old, "Phần trăm thay đổi") * 100


def pp_change(new_pct: float, old_pct: float) -> float:
    """Chênh lệch giữa hai tỷ lệ, đơn vị điểm phần trăm."""
    return new_pct - old_pct


def gold_vnd_per_luong(usd_oz: float, usdvnd: float) -> float:
    return usd_oz * usdvnd * GRAM_PER_LUONG / GRAM_PER_OZ


def gold_premium(gold: dict[str, Any] | None, sjc_sell: dict[str, Any] | None, fx_sell: dict[str, Any] | None) -> dict[str, Any] | None:
    """Chỉ tính khi ba giá cùng ngày dữ liệu; dùng tỷ giá bán và SJC bán ra."""
    if not (gold and sjc_sell and fx_sell):
        return None
    if len({x["event_date"][:10] for x in (gold, sjc_sell, fx_sell)}) != 1:
        return None
    base = gold_vnd_per_luong(gold["value_number"], fx_sell["value_number"])
    diff = sjc_sell["value_number"] - base
    return {
        "converted": base,
        "premium": diff,
        "pct": diff / base * 100,
        "date": gold["event_date"][:10],
        "sources": [gold["source_id"], sjc_sell["source_id"], fx_sell["source_id"]],
    }


def is_trading_day(d: date, holidays: set[date]) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in FIXED_HOLIDAYS and d not in holidays


def last_session(now_local: datetime, holidays: set[date]) -> date:
    """Phiên hoàn tất gần nhất; trong ngày giao dịch chỉ tính hôm nay sau giờ đóng cửa."""
    d = now_local.date()
    if now_local.hour < CLOSE_HOUR:
        d -= timedelta(days=1)
    while not is_trading_day(d, holidays):
        d -= timedelta(days=1)
    return d
