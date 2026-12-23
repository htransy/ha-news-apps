import copy

import pytest

from app.providers.mock_provider import MockProvider
from app.validation import gates as g

_CACHE = {}


@pytest.fixture
def built(request):
    if not _CACHE:
        _CACHE.update(request.getfixturevalue("fresh"))
    return {**_CACHE, "ledger": copy.copy(_CACHE["ledger"])}  # test chỉ gán lại danh sách evidence


@pytest.fixture
def fresh(env, db):
    """Một báo cáo mock hoàn chỉnh cùng các đầu vào của cổng, để làm hỏng từng thứ một."""
    jobs, made, run, box = env
    seen = {}
    orig = g.evaluate

    def spy(md, day, ledger, calc, nums):
        seen.update(md=md, day=day, ledger=ledger, calc=calc, nums=nums)
        return orig(md, day, ledger, calc, nums)

    g.evaluate = spy
    try:
        r = run()
    finally:
        g.evaluate = orig
    assert r["status"] == "passed", r["error"]
    return seen


def ids(b, md=None, sev=None):
    res = g.evaluate(md if md is not None else b["md"], b["day"], b["ledger"], b["calc"], b["nums"])
    return {i.id for i in res.issues if sev is None or i.severity == sev}, res


def test_clean_report_has_no_critical(built):
    assert ids(built, sev="critical")[0] == set()


@pytest.mark.parametrize(
    "old,new,issue",
    [
        ("BẢN TIN SÁNG NGÀY", "Bản tin sáng ngày", "opening"),
        ("LUẬN ĐỀ TRUNG TÂM CỦA NGÀY", "LUẬN ĐỀ", "heading:LUẬN ĐỀ TRUNG TÂM CỦA NGÀY"),
        ("QUYẾT ĐỊNH PHÂN BỔ VỐN TRUNG TÂM", "PHÂN BỔ", "heading:QUYẾT ĐỊNH PHÂN BỔ VỐN TRUNG TÂM"),
        ("| Tài sản/chủ đề |", "| Tài sản |", "alloc_table"),
        ("| Tiền mặt |", "| Khác |", "alloc:Tiền mặt"),
        ("# PHẦN 7.", "# MỤC 7.", "part7"),
        ("# TỰ ĐÁNH GIÁ CHẤT LƯỢNG", "# ĐÁNH GIÁ", "heading:TỰ ĐÁNH GIÁ CHẤT LƯỢNG"),
        ("H-20261124-02", "H-X", "code:H-20261124-02"),
        ("### Dữ liệu mô phỏng của phần 4", "### Sản phẩm công nghệ mới", "tech_heading"),
        ("Thị trường có thể đang sai vì", "Thị trường sai", "text2:Thị trường có thể đang sai vì"),
        ("Không áp dụng", "15 lần", "text6:Không áp dụng"),
        ("23.450.000", "23.450.001", "pnl_mismatch"),
        ("[S001]", "[S998]", "unknown_source"),
        ("| Dự án số 3 | Quyết định | Ngân sách | Đang làm | Quý sau |", "", "hanoi_matrix"),
    ],
)
def test_each_defect_is_caught(built, old, new, issue):
    assert old in built["md"]
    found, res = ids(built, built["md"].replace(old, new), "critical")
    assert issue in found
    assert g.verdict(dict.fromkeys(range(1, 11), 3), len(res.critical)) == "not_passed"


def test_text_after_closing(built):
    assert "closing" in ids(built, built["md"] + "\nCảm ơn đã đọc")[0]


def test_thin_part_and_empty_table(built):
    parts = g.split_parts(built["md"])
    f, res = ids(built, built["md"].replace(parts[3], "# PHẦN 3. X\n\nNgắn.\n\n"))
    assert "thin3" in f and res.caps[6] == 1
    f, _ = ids(built, built["md"].replace("| Quyết định | Ngân sách | Đang làm | Quý sau |", "|  |  |  |  |"))
    assert "empty_table8" in f


def test_invented_and_miscited_numbers(built):
    mark = "### Dữ liệu mô phỏng của phần 5\n"
    f, _ = ids(built, built["md"].replace(mark, mark + "\nThanh khoản 98.765 tỷ, tăng 77,7%, 5.432 mã, 66,6%, 8.888 tỷ.\n"), "critical")
    assert "invented5" in f
    f, _ = ids(built, built["md"].replace(mark, mark + "\nThanh khoản 98.765 tỷ [S001], tăng 77,7% [S001], 5.432 mã, 66,6%, 8.888 tỷ [S001].\n"), "critical")
    assert "miscited5" in f


def test_dates_and_document_numbers_not_flagged():
    assert g.significant("Ngày 15/03/2026, Quyết định 96/2026/QĐ-UBND, Nghị định 86/2018/NĐ-CP, năm 2045, 5 dự án [S012] H-20261110-01 lúc 06:08") == []
    assert g.significant("QUY HOẠCH TẦM NHÌN 100 NĂM") == [] and g.significant("Vốn 100 tỷ, tầm nhìn 100 năm") == ["100"]
    assert g.significant("Giá 23.450 đồng, tăng 1,5% và 120 mã") == ["23.450", "1,5", "120"]


def test_unsynced_gold_premium_blocked(built):
    b = {**built, "calc": {**built["calc"], "gold": None}}
    mark = "### Dữ liệu mô phỏng của phần 4\n"
    f, _ = ids(b, b["md"].replace(mark, mark + "\nSJC cao hơn giá quy đổi 15,5 triệu đồng.\n"))
    assert "gold_unsynced" in f


@pytest.mark.parametrize("key,crit", [("acb_close", 7), ("foreign_flow", 7), ("wti", 8), ("sjc_sell", 8), ("vn_policy", 6), ("intl_news", 5), ("hanoi_project", 9)])
def test_missing_data_caps_score(built, key, crit):
    led = built["ledger"]
    led.evidence = [e for e in led.evidence if e["data_key"] != key]
    f, res = ids(built)
    assert f"data:{key}" in f
    assert g.final_scores(dict.fromkeys(range(1, 11), 3), res)[crit] <= 1


def test_scores_cannot_rise_without_evidence():
    res = g.GateResult()
    raw, prev = dict.fromkeys(range(1, 11), 3), dict.fromkeys(range(1, 11), 2)
    assert sum(g.final_scores(raw, res, prev, set()).values()) == 20
    assert sum(g.final_scores(raw, res, prev, {7}).values()) == 21
    assert g.final_scores({}, res) == dict.fromkeys(range(1, 11), 0)


def test_verdict_threshold():
    s = dict.fromkeys(range(1, 11), 3) | {1: 0}
    assert g.verdict(s, 0) == "passed" and g.verdict(s, 1) == "not_passed" and g.verdict(s | {2: 2}, 0) == "not_passed"


def test_mock_is_named_mock():
    assert MockProvider.name == "mock"
