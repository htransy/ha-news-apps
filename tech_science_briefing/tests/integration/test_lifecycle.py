"""Khởi động lại, chạy chồng, hủy và các giới hạn."""

import asyncio

import pytest
from app.controller import RunRejected
from app.providers.mock import MockWorld
from app.state_machine import approval_problems
from helpers import controller, phase, phases, run


def test_10_restart_during_remediate_1(tmp_path):
    w = MockWorld()
    ctl, _ = controller(tmp_path, w)
    stopped = []

    def bad_then_stop(data, _ctx):
        if phase(ctl) == "REMEDIATE_1" and not stopped:
            stopped.append(1)
            raise asyncio.CancelledError  # như khi add-on bị tắt giữa chừng
        elif phase(ctl) == "DRAFT":
            data["summary"][0]["evidence_ids"] = ["E999999"]
        return data
    w.hooks["synthesis"] = bad_then_stop

    async def first():
        ctl.start("manual")
        await asyncio.gather(ctl.task, return_exceptions=True)
    asyncio.run(first())
    row = ctl.db.one("SELECT * FROM runs")
    assert (row["phase"], row["active"]) == ("REMEDIATE_1", 1)
    done = ctl.db.value("SELECT COUNT(*) FROM queries WHERE status='OK'")
    ctl.db.close()

    ctl, _ = controller(tmp_path, w)

    async def second():
        assert ctl.recover() == row["id"]
        await ctl.task
    asyncio.run(second())
    after = ctl.db.one("SELECT * FROM runs")
    assert (after["status"], after["resume_count"]) == ("approved", 1)
    assert phases(ctl.db, 1).count("REMEDIATE_1") == 1
    assert ctl.db.value("SELECT COUNT(*) FROM queries WHERE status='OK'") >= done
    assert not ctl.db.all("SELECT kind, query_text FROM queries WHERE status='OK' "
                          "GROUP BY kind, query_text HAVING COUNT(*)>1")


def test_10b_stale_run_is_closed_on_restart(tmp_path):
    ctl, _ = controller(tmp_path)
    ctl.db.insert("runs", trigger_type="manual", report_date="2026-01-01", status="researching",
                  started_at="2026-01-01T00:00:00+00:00", phase="RESEARCH_R03", active=1, dry_run=0,
                  prompt_version="x", software_version="x")
    assert ctl.recover() is None
    r = ctl.db.one("SELECT * FROM runs")
    assert r["status"] == "failed"
    assert r["failure_reason"].startswith("INTERRUPTED")


def test_11_two_runs_at_once(tmp_path):
    ctl, _ = controller(tmp_path)

    async def go():
        ctl.start("manual")
        with pytest.raises(RunRejected, match="Đang có"):
            ctl.start("scheduled")
        await ctl.task
    asyncio.run(go())
    assert ctl.db.value("SELECT COUNT(*) FROM runs") == 1


def test_12_cancel(tmp_path):
    w = MockWorld()
    ctl, _ = controller(tmp_path, w)

    def stop(data, _ctx):
        if phase(ctl) == "RESEARCH_R03":
            ctl.cancel()
        return data
    w.hooks["extract"] = stop
    r = run(ctl)
    assert (r["status"], r["active"]) == ("cancelled", None)
    assert not ctl.db.value("SELECT COUNT(*) FROM reports")
    assert not (ctl.settings.reports_dir / "latest.json").exists()
    w.hooks.clear()
    assert run(ctl)["status"] == "approved"  # khóa đã nhả, chạy lại được


def test_limits_and_schedule_switch(tmp_path):
    ctl, _ = controller(tmp_path, max_runs_per_day=0)
    with pytest.raises(RunRejected, match="max_runs_per_day"):
        ctl.start("manual")
    ctl.set_enabled(False)
    with pytest.raises(RunRejected, match="tắt"):
        ctl.start("scheduled")


def test_runtime_limit_is_logged(tmp_path):
    ctl, _ = controller(tmp_path, max_runtime_minutes=0)
    r = run(ctl)
    assert r["status"] == "failed"
    assert "RUNTIME" in r["failure_reason"]


def test_llm_budget_is_respected(tmp_path):
    ctl, w = controller(tmp_path, max_llm_calls=12)
    r = run(ctl)
    assert len(w.llm_calls) <= 12
    assert not r["approved"] or not approval_problems(ctl.db, r["id"])


def test_second_day_repeats_are_rejected(tmp_path):
    ctl, _ = controller(tmp_path)
    assert run(ctl)["status"] == "approved"
    r = run(ctl)  # cùng dữ liệu: mọi nguồn đã đưa trong 15 ngày
    assert not r["approved"]
    assert ctl.db.value("SELECT COUNT(*) FROM candidates WHERE run_id=2 AND "
                        "reason='Đã đưa trong 15 ngày gần nhất'")
