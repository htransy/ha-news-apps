import json
import logging
import sqlite3
import threading
import time

import pytest

from app import config
from app.job_manager import JobManager
from app.storage import MIGRATIONS, Storage
from app.util import REDACTOR, JsonFormatter, atomic_write


def cmd(cid, action="run", **kw):
    return {"action": action, "command_id": cid, **kw}


@pytest.fixture
def jobs(cfg, db):
    return JobManager(cfg, db, lambda *a: {"outcome": "passed", "score": 30, "rounds": 0})


def test_migration_upgrade_and_no_downgrade(tmp_path):
    s = Storage(tmp_path)
    s.set_setting("model", "x")
    s.close()
    con = sqlite3.connect(tmp_path / "briefing.db")
    con.executescript("DROP INDEX idx_runs_queue; PRAGMA user_version=1;")
    con.close()
    s = Storage(tmp_path)
    assert s.settings() == {"model": "x"} and s._one("PRAGMA user_version")["user_version"] == len(MIGRATIONS)
    s.close()
    con = sqlite3.connect(tmp_path / "briefing.db")
    con.execute("PRAGMA user_version=99")
    con.close()
    with pytest.raises(RuntimeError, match="mới hơn"):
        Storage(tmp_path)


def test_duplicate_command_and_lock(jobs):
    assert jobs.submit(cmd("same-1"))["code"] == "queued"
    assert jobs.submit(cmd("same-1"))["code"] == "duplicate"
    assert jobs.submit(cmd("other-1"))["code"] == "busy"


def test_concurrent_submit_only_one_wins(jobs, db):
    out = []
    ts = [threading.Thread(target=lambda i=i: out.append(jobs.submit(cmd(f"par-{i}"))["code"])) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == ["busy"] * 19 + ["queued"] and len(db.runs()) == 1


def test_already_passed_and_force(jobs, db):
    r = jobs.submit(cmd("p-01"))
    db.update_run(r["run_id"], status="passed")
    db.publish(r["run_id"], jobs.today(), "passed", 28, {"report.md": "x"})
    assert jobs.submit(cmd("p-02", reason="scheduled"))["code"] == "already_passed"
    assert jobs.submit(cmd("p-03", force="true"))["code"] == "already_passed"  # chỉ nhận true thật
    assert jobs.submit(cmd("p-04", force=True))["code"] == "queued"


@pytest.mark.parametrize(
    "c,code",
    [
        (cmd("ab"), "bad_command_id"),
        ({"action": "run"}, "bad_command_id"),
        (cmd("x" * 10, "rm"), "bad_action"),
        (cmd("old-1", ts=1.0), "stale"),
        (cmd("ts-1", ts="abc"), "bad_ts"),
        (cmd("d-001", report_date="2020-01-01"), "bad_date"),
        (cmd("c-001", "cancel"), "nothing_to_cancel"),
    ],
)
def test_bad_commands(jobs, c, code):
    assert jobs.submit(c)["code"] == code


def test_restart_recovery(cfg, db):
    j = JobManager(cfg, db, None)
    a = j.submit(cmd("run-a"))["run_id"]
    db.update_run(a, status="researching", progress=30)
    db.close()
    s2 = Storage(cfg.data_dir)
    assert s2.recover_interrupted() == [a]
    r = s2.run(a)
    assert r["status"] == "aborted" and r["finished_at"] and s2.latest_success() is None
    assert json.loads((cfg.data_dir / "runs" / f"{a}.json").read_text("utf-8"))["status"] == "aborted"
    s2.close()


def test_queue_survives_restart(cfg, db):
    rid = JobManager(cfg, db, None).submit(cmd("keep-1"))["run_id"]
    db.close()
    s2 = Storage(cfg.data_dir)
    j = JobManager(cfg, s2, lambda *a: {"outcome": "not_passed", "score": 9, "rounds": 3})
    j.start()
    for _ in range(300):
        if s2.run(rid)["status"] == "failed":
            break
        time.sleep(0.01)
    assert s2.run(rid)["score"] == 9
    j.stop()
    s2.close()


def test_stale_queue_not_run(cfg, db, jobs):
    rid = jobs.submit(cmd("yday-1"))["run_id"]
    db.update_run(rid, report_date="2020-01-01")
    assert jobs.execute(db.run(rid))["status"] == "aborted"


def test_revisions_and_no_overwrite(jobs, db):
    dirs = []
    for i in range(3):
        rid = jobs.submit(cmd(f"rev-{i}", "retry"))["run_id"]
        db.update_run(rid, status="passed")
        dirs.append(db.publish(rid, "2026-12-23", "passed", 27 + i, {"report.md": f"bản {i}"}))
    assert [d["revision"] for d in dirs] == [1, 2, 3]
    assert [(db.reports_dir / d["dir"] / "report.md").read_text("utf-8") for d in dirs] == ["bản 0", "bản 1", "bản 2"]


def test_empty_report_refused_and_rolled_back(jobs, db):
    rid = jobs.submit(cmd("emp-1"))["run_id"]
    with pytest.raises(ValueError):
        db.publish(rid, "2026-12-23", "passed", 30, {"report.md": "  "})
    with pytest.raises(sqlite3.IntegrityError):
        db.publish(rid, "2026-12-23", "sai", 30, {"report.md": "x"})
    assert db.latest_report() is None


def test_atomic_write_keeps_old_on_failure(tmp_path, monkeypatch):
    p = tmp_path / "a.txt"
    atomic_write(p, "cũ")
    monkeypatch.setattr("os.replace", lambda *a: (_ for _ in ()).throw(OSError("đầy đĩa")))
    with pytest.raises(OSError):
        atomic_write(p, "mới")
    assert p.read_text("utf-8") == "cũ" and len(list(tmp_path.iterdir())) == 1


def test_history_search_is_literal_and_vietnamese(jobs, db):
    rid = jobs.submit(cmd("his-1"))["run_id"]
    db.update_run(rid, status="passed")
    db.publish(rid, "2026-12-23", "passed", 30, {"report.md": "Cầu Trần Hưng Đạo 100%"})
    assert db.history("TRẦN HƯNG") and db.history("100%") and not db.history("1%0") and not db.history("x' OR 1=1 --")
    assert db.history(status="passed") and not db.history(status="not_passed")


def test_retention_never_deletes_reports(jobs, db):
    a = jobs.submit(cmd("ret-1"))["run_id"]
    db.update_run(a, status="passed", queued_at="2020-01-01T00:00:00+00:00")
    db.publish(a, "2020-01-01", "passed", 30, {"report.md": "x"})
    db.put_data(a, "sources", [])
    b = jobs.submit(cmd("ret-2"))["run_id"]
    db.update_run(b, status="failed", queued_at="2020-01-02T00:00:00+00:00")
    db.put_data(b, "plan", {})
    assert db.prune(0) == 0 and db.prune(30) == 1
    assert db.latest_success() and db.get_data(a, "sources") == []


def test_secrets_redacted(tmp_path):
    (tmp_path / "o.json").write_text(json.dumps({"provider": "openai", "openai_api_key": "khoa-bi-mat-123", "mqtt_password": "matkhau9"}), "utf-8")
    c = config.load(tmp_path / "o.json")
    assert "khoa-bi-mat-123" not in repr(c) and c.public()["openai_api_key"] is True and "matkhau9" not in str(c.public())
    rec = logging.LogRecord("x", 20, "", 0, "key %s Authorization: Bearer abcdefghijkl sk-ant-abcdef123456 matkhau9", ("khoa-bi-mat-123",), None)
    REDACTOR.filter(rec)
    line = JsonFormatter().format(rec)
    assert not any(s in line for s in ("khoa-bi-mat-123", "abcdefghijkl", "sk-ant-abc", "matkhau9"))


@pytest.mark.parametrize("k,v", [("anthropic_api_key", "x"), ("data_dir", "/"), ("max_repair_rounds", 9), ("provider", "mock"), ("model", "a b"), ("max_cost_usd", -1)])
def test_dashboard_cannot_edit(k, v):
    with pytest.raises(ValueError):
        config.validate_edit(k, v)
