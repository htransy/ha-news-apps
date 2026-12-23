"""Số liệu công khai, không cần key. Mỗi chỉ số ghi rõ ngày dữ liệu và nguồn; thiếu thì ghi thiếu."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..research.numbers import near, vn

log = logging.getLogger("free.market")
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
Fetch = Callable[[str], str]


@dataclass
class Quote:
    key: str
    label: str
    value: float
    unit: str
    digits: int
    day: date
    source: str
    url: str
    pct: float | None = None
    note: str = ""
    sid: str = ""

    def text(self) -> str:
        return f"{vn(self.value, self.digits)} {self.unit}".strip()

    def change(self) -> str:
        return "Không có" if self.pct is None else f"{'+' if self.pct > 0 else ''}{vn(self.pct, 2)}%"


def _dnse(fetch: Fetch, symbol: str, session: date, index: bool = False) -> Quote:
    end = int(datetime(session.year, session.month, session.day, 23, 59, tzinfo=VN_TZ).timestamp())
    url = f"https://services.entrade.com.vn/chart-api/v2/ohlcs/{'index' if index else 'stock'}?from={end - 20 * 86400}&to={end}&symbol={symbol}&resolution=1D"
    d = json.loads(fetch(url))
    bars = [(datetime.fromtimestamp(t, VN_TZ).date(), float(c)) for t, c in zip(d["t"], d["c"], strict=True)]
    bars = [b for b in bars if b[0] <= session and b[1] > 0]
    day, close = bars[-1]
    pct = (close / bars[-2][1] - 1) * 100 if len(bars) > 1 else None
    label = "VN-Index" if index else f"Cổ phiếu {symbol}"
    return Quote(symbol, label, close if index else close * 1000, "điểm" if index else "đồng", 2 if index else 0, day, "DNSE", url, pct)


def _vndirect(fetch: Fetch, symbol: str, session: date) -> Quote:
    url = f"https://api-finfo.vndirect.com.vn/v4/stock_prices?sort=date&q=code:{symbol}&size=10&page=1"
    rows = [(date.fromisoformat(r["date"]), float(r["close"]), float(r["basicPrice"])) for r in json.loads(fetch(url))["data"]]
    day, close, ref = max(r for r in rows if r[0] <= session)
    return Quote(symbol, f"Cổ phiếu {symbol}", close * 1000, "đồng", 0, day, "VNDIRECT", url, (close / ref - 1) * 100 if ref else None)


def stock(fetch: Fetch, symbol: str, session: date) -> Quote:
    """Hai nguồn độc lập: khớp thì ghi đã đối chiếu, lệch thì nêu cả hai số."""
    got, errs = [], []
    for f in (_dnse, _vndirect):
        try:
            got.append(f(fetch, symbol, session))
        except Exception as e:  # dữ liệu ngoài có thể sai theo mọi kiểu
            errs.append(f"{f.__name__[1:]}: {type(e).__name__}")
    if not got:
        raise ValueError("; ".join(errs))
    got.sort(key=lambda q: q.day, reverse=True)
    q = got[0]
    if len(got) == 1:
        q.note = "Một nguồn, chưa đối chiếu"
    elif got[1].day != q.day:
        q.note = f"{got[1].source} chưa có dữ liệu ngày này"
    elif near(q.value, got[1].value, 0.002):
        q.note = f"Khớp {got[1].source}"
    else:
        q.note = f"LỆCH: {got[1].source} ghi {got[1].text()}"
    return q


def yahoo(symbol: str, key: str, label: str, unit: str) -> Callable[[Fetch, date], Quote]:
    def get(fetch: Fetch, session: date) -> Quote:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=5d&interval=1d"
        r = json.loads(fetch(url))["chart"]["result"][0]
        closes = [c for c in r["indicators"]["quote"][0]["close"] if c]
        price = float(r["meta"]["regularMarketPrice"])
        day = datetime.fromtimestamp(r["meta"]["regularMarketTime"], ZoneInfo("America/New_York")).date()
        return Quote(key, label, price, unit, 2, day, "Yahoo Finance", url, (price / closes[-2] - 1) * 100 if len(closes) > 1 else None)

    return get


def fred_brent(fetch: Fetch, session: date) -> Quote:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILBRENTEU&cosd={session - timedelta(days=30)}"
    rows = re.findall(r"(\d{4}-\d{2}-\d{2}),(\d+(?:\.\d+)?)", fetch(url))
    day, val = rows[-1]
    return Quote("BRENT", "Dầu Brent giao ngay", float(val), "USD/thùng", 2, date.fromisoformat(day), "FRED", url, (float(val) / float(rows[-2][1]) - 1) * 100)


def sjc(fetch: Fetch, session: date) -> Quote:
    url = "https://sjc.com.vn/GoldPrice/Services/PriceService.ashx"
    d = json.loads(fetch(url))
    r = next(x for x in d["data"] if x["TypeName"].startswith("Vàng SJC 1L"))
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", d["latestDate"])
    if not m:
        raise ValueError("thiếu ngày")
    day = date(int(m[3]), int(m[2]), int(m[1]))
    return Quote("SJC", "Vàng SJC bán ra", float(r["SellValue"]), "đồng/lượng", 0, day, "SJC", url, None, f"Mua vào {vn(float(r['BuyValue']))}")


def vcb(fetch: Fetch, session: date) -> Quote:
    url = "https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx"
    raw = fetch(url)
    tag = re.search(r'<Exrate[^>]*CurrencyCode="USD"[^>]*>', raw)
    when = re.search(r"<DateTime>(\d+)/(\d+)/(\d{4})", raw)
    if not tag or not when:
        raise ValueError("thiếu dòng USD")
    v = {k: float(x.replace(",", "")) for k, x in re.findall(r'(Buy|Transfer|Sell)="([\d,.]+)"', tag.group())}
    note = f"Mua chuyển khoản {vn(v['Transfer'])}" if "Transfer" in v else ""
    return Quote("USDVND", "USD/VND Vietcombank bán ra", v["Sell"], "đồng", 0, date(int(when[3]), int(when[1]), int(when[2])), "Vietcombank", url, None, note)


def ust10(fetch: Fetch, session: date) -> Quote:
    rows: list[tuple[str, str]] = []
    for d in (session, session.replace(day=1) - timedelta(days=1)):  # đầu tháng tệp của tháng mới còn trống
        url = f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month={d:%Y%m}"
        rows = sorted(re.findall(r"<d:NEW_DATE[^>]*>(\d{4}-\d{2}-\d{2}).*?<d:BC_10YEAR[^>]*>([\d.]+)<", fetch(url), re.S))
        if rows:
            break
    day, val = rows[-1]
    return Quote("UST10", "Lợi suất trái phiếu Mỹ 10 năm", float(val), "%/năm", 2, date.fromisoformat(day), "Bộ Tài chính Mỹ", url)


# (khóa, nhãn khi thiếu, các cách lấy theo thứ tự, số ngày lịch còn coi là mới)
def _plan(tickers: list[str]) -> list[tuple[str, str, list[Callable[[Fetch, date], Quote]], int]]:
    return [
        ("VNINDEX", "VN-Index", [lambda f, s: _dnse(f, "VNINDEX", s, index=True)], 0),
        *((t, f"Cổ phiếu {t}", [lambda f, s, t=t: stock(f, t, s)], 0) for t in tickers),
        ("SJC", "Vàng SJC", [sjc], 4),
        ("XAU", "Vàng thế giới", [yahoo("GC=F", "XAU", "Vàng thế giới, hợp đồng COMEX", "USD/ounce")], 4),
        ("USDVND", "Tỷ giá USD/VND", [vcb], 4),
        ("BRENT", "Dầu Brent", [yahoo("BZ=F", "BRENT", "Dầu Brent, hợp đồng tương lai", "USD/thùng"), fred_brent], 8),
        ("UST10", "Lợi suất Mỹ 10 năm", [ust10], 6),
        ("SPX", "S&P 500", [yahoo("%5EGSPC", "SPX", "S&P 500", "điểm")], 5),
    ]


def collect(fetch: Fetch, today: date, session: date, tickers: list[str]) -> tuple[list[Quote], list[str], set[str]]:
    """Trả về (giá, dữ liệu thiếu, khóa đã cũ). Giá cũ vẫn hiện kèm ngày, nhưng không tính là đạt."""

    def one(p: tuple[str, str, list[Callable[[Fetch, date], Quote]], int]) -> tuple[Quote | None, str]:
        errs = []
        for get in p[2]:
            try:
                return get(fetch, session), ""
            except Exception as e:  # nguồn ngoài đổi định dạng không được làm hỏng bản tin
                errs.append(f"{type(e).__name__}: {e}"[:100])
        log.warning("Thiếu %s: %s", p[1], "; ".join(errs))
        return None, f"{p[1]}: {'; '.join(errs)}"

    plan = _plan(tickers)
    with ThreadPoolExecutor(4) as pool:
        res = list(pool.map(one, plan))
    stale = {q.key for (q, _), (_, _, _, age) in zip(res, plan, strict=True) if q and (q.day < session if age == 0 else (today - q.day).days > age)}
    return [q for q, _ in res if q], [m for _, m in res if m], stale
