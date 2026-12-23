from datetime import date, datetime

import pytest
from conftest import SPEC

from app.research.numbers import all_numbers, readings, supported, vn
from app.validation import calc as c


def test_portfolio_from_spec():
    pos = c.positions_from_spec(SPEC.read_text("utf-8"))
    pf = c.portfolio(pos, {"ACB": 23450, "HPG": 26800})
    acb, hpg = pf["rows"]
    assert (acb["value"], acb["pnl"]) == (23_450_000, 3_450_000)
    assert acb["pct"] == pytest.approx(17.25)
    assert (hpg["value"], hpg["pnl"]) == (26_800_000, 1_800_000)
    assert hpg["pct"] == pytest.approx(7.2)
    assert (pf["cost"], pf["value"], pf["pnl"]) == (45_000_000, 50_250_000, 5_250_000)
    assert pf["pct"] == pytest.approx(11.6667, abs=1e-4)


def test_loss_and_missing_price():
    pos = c.positions_from_spec(SPEC.read_text("utf-8"))
    assert c.portfolio(pos, {"ACB": 20000, "HPG": 20000})["pnl"] == -5_000_000
    assert c.portfolio(pos, {"ACB": 20000}) is None


def test_spec_cost_mismatch():
    with pytest.raises(c.CalcError):
        c.positions_from_spec("- ACB: 1.000 cổ phiếu, mua, giá vốn 20.000 đồng/cổ phiếu, tổng vốn 20.100.000 đồng")


def test_ratios():
    assert c.pe(23450, 3350) == pytest.approx(7.0)
    assert c.pb(26800, 13400) == pytest.approx(2.0)
    assert c.roe(20, 90, 110) == pytest.approx(20.0)
    assert c.roa(20, 900, 1100) == pytest.approx(2.0)
    assert c.ev_ebitda(100, 50, 30, 20) == pytest.approx(6.0)
    assert c.net_debt_ebitda(50, 30, 20) == pytest.approx(1.0)
    with pytest.raises(c.CalcError):
        c.pe(10, -1)


@pytest.mark.parametrize("fn,args", [(c.ev_ebitda, (100, 50, 30, 20)), (c.net_debt_ebitda, (50, 30, 20))])
def test_bank_not_applicable(fn, args):
    with pytest.raises(c.CalcError, match="Không áp dụng"):
        fn(*args, is_bank=True)


def test_units_and_points():
    assert c.to_dong(12.5, "triệu đồng") == c.to_dong(12500, "nghìn đồng") == c.to_dong(0.0125, "tỷ đồng") == pytest.approx(12_500_000)
    with pytest.raises(c.CalcError):
        c.to_dong(1, "đô")
    assert c.pct_change(5.5, 5.0) == pytest.approx(10.0)
    assert c.pp_change(5.5, 5.0) == pytest.approx(0.5)


def test_gold():
    assert c.gold_vnd_per_luong(31.1034768, 1) == pytest.approx(37.5)
    e = lambda v, d: {"value_number": v, "event_date": d, "source_id": "S001"}  # noqa: E731
    ok = c.gold_premium(e(4000, "2026-12-22"), e(150e6, "2026-12-22T09:00"), e(26000, "2026-12-22"))
    assert ok["converted"] == pytest.approx(4000 * 26000 * 37.5 / 31.1034768)
    assert c.gold_premium(e(4000, "2026-12-21"), e(150e6, "2026-12-22"), e(26000, "2026-12-22")) is None
    assert c.gold_premium(None, e(1, "2026-12-22"), e(1, "2026-12-22")) is None


@pytest.mark.parametrize(
    "now,want",
    [
        (datetime(2026, 12, 23, 6, 8), date(2026, 12, 22)),  # thứ Tư sáng sớm
        (datetime(2026, 12, 23, 14, 59), date(2026, 12, 22)),  # trong phiên
        (datetime(2026, 12, 23, 15, 1), date(2026, 12, 23)),
        (datetime(2026, 12, 21, 6, 8), date(2026, 12, 18)),  # thứ Hai lấy thứ Sáu
        (datetime(2026, 12, 27, 20, 0), date(2026, 12, 25)),  # Chủ Nhật
        (datetime(2026, 9, 3, 6, 8), date(2026, 9, 1)),  # sau 2/9
    ],
)
def test_session(now, want):
    assert c.last_session(now, set()) == want


def test_session_configured_holiday():
    assert c.last_session(datetime(2026, 12, 23, 6, 8), {date(2026, 12, 22)}) == date(2026, 12, 21)


def test_number_readings():
    assert readings("23.450") == {23450.0, 23.45}
    assert readings("1.712,35") == {1712.35}
    assert readings("1,712.35") == {1712.35}
    assert supported(23450, all_numbers("Giá 23,45 nghìn đồng"))
    assert supported(153_200_000, all_numbers("bán ra 153,2 triệu"))
    assert not supported(23450, all_numbers("Giá 24,45"))
    assert vn(12_500_000) == "12.500.000" and vn(6.108, 2) == "6,11"
