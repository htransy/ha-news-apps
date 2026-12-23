"""Hồi quy: mỗi lỗi từng gặp khi chạy quy trình V3.0 bằng tay có một ca kiểm thử."""

import re

from app.providers.base import ProviderError
from app.providers.mock import MockWorld
from app.state_machine import approval_problems
from helpers import EditedWorld, controller, events, report_md, run


def test_regression_one_query_then_write(tmp_path):
    ctl, w = controller(tmp_path, max_search_queries=1)
    r = run(ctl)
    assert len(w.queries) == 1
    assert not r["approved"]
    assert {x[0] for x in events(ctl.db, r["id"], "LIMIT_HIT")} & {"SEARCH_QUERIES"}


def test_regression_r07_skipped_but_21_headings(tmp_path):
    w = MockWorld()
    w.hit_count = lambda g, s, q: 0 if g == "R07" else 3
    ctl, _ = controller(tmp_path, w)
    r = run(ctl)
    md = report_md(ctl, r["id"])
    assert len(re.findall(r"^## \d+\. ", md, re.M)) == 21  # đủ tiêu đề vẫn không được đạt
    assert r["status"] == "limited"
    assert "THIẾU RÀ SOÁT" in md
    assert r["hard_gate_passed"] == 0


def test_regression_model_cannot_raise_its_score(tmp_path):
    w = MockWorld()
    w.hooks["critic"] = lambda d, c: d | {"deductions": dict.fromkeys(d["deductions"], -9), "score": 50}
    w.hit_count = lambda g, s, q: 3 if g != "R08" else 0
    ctl, _ = controller(tmp_path, w)
    r = run(ctl)
    assert r["score_total"] < 50
    assert not r["approved"]


def test_regression_aggregator_is_not_original(tmp_path):
    def edit(h, html):
        h.source_type = "AGGREGATOR"
        return html
    ctl, _ = controller(tmp_path, EditedWorld(16, edit))
    run(ctl)
    rows = ctl.db.all("SELECT kind, verification_status FROM evidence WHERE section_id=16")
    assert rows
    assert {(x["kind"], x["verification_status"]) for x in rows} == {("news", "INSUFFICIENT")}


def test_regression_status_and_flag_always_agree(tmp_path):
    """Với nhiều kiểu hỏng khác nhau, approved=1 chỉ khi tính lại từ CSDL không còn vấn đề."""
    worlds = [MockWorld() for _ in range(3)]
    worlds[0].llm_error = lambda p, n: ProviderError("HTTP_500") if n % 3 == 0 else None
    worlds[1].hooks["draft_sections"] = lambda d, c: {"sections": []}
    worlds[2].hooks["synthesis"] = lambda d, c: d | {"trends": [], "recommendations": []}
    for i, w in enumerate(worlds):
        ctl, _ = controller(tmp_path / str(i), w)
        r = run(ctl)
        assert r["status"] in ("approved", "limited", "failed")
        assert bool(r["approved"]) == (r["status"] == "approved")
        if r["approved"]:
            assert approval_problems(ctl.db, r["id"]) == []
            assert "CHƯA ĐẠT" not in report_md(ctl, r["id"]).split("## 1.")[0]
