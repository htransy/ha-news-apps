import json
import shutil
import threading
import time

import pytest

from app import spec
from app.providers.base import Meter, ProviderError
from app.providers.mock_provider import MockProvider
from app.validation import gates


def test_pass_publishes_everything(env, db, cfg):
    _, made, run, box = env
    r = run()
    assert (r["status"], r["outcome"], r["score"], r["rounds"]) == ("passed", "passed", 28, 0), r["error"]  # nguồn mock không chính thức nên tiêu chí 6 bị trừ
    rep = db.latest_success()
    d = db.reports_dir / rep["dir"]
    assert {p.name for p in d.iterdir()} == {"report.md", "report.html", "metadata.json", "sources.json", "evidence.json", "validation.json"}
    meta = json.loads((d / "metadata.json").read_text("utf-8"))
    assert meta["spec_sha256"] == r["spec_sha256"] == spec.load(cfg.spec_path).sha256
    assert all(s["url"].startswith("https://") for s in json.loads((d / "sources.json").read_text("utf-8")))
    assert len(db.get_data(r["run_id"], "handoff")["rows"]) == 11
    assert made[0].calls.count("research") == 9 and made[0].calls.count("review") == 1 and len(made[0].calls) > 25
    assert box["events"][-1]["status"] == "passed"
    assert "[S001](<https://" in rep["markdown"]


def test_ai_code_never_closed_and_table_matches(env, db):
    _, _, run, _ = env
    r = run()
    row = next(x for x in db.get_data(r["run_id"], "handoff")["rows"] if x["code"] == "H-20261110-05")
    assert row["status"] == "CHƯA HOÀN THÀNH" and "Bảo lưu" in row["decision"]


def test_mock_provider_never_counts_as_real(env, db):
    _, _, run, box = env
    box["cls"] = MockProvider
    assert run()["status"] == "passed"
    assert db.latest_success() is None and db.latest_report() is None and db.history()[0]["is_test"] == 1
    assert run()["status"] == "passed"  # bản kiểm thử không chặn bản thật


def test_weak_run_repairs_then_not_passed_keeps_success(env, db):
    _, made, run, box = env
    good = run()
    before = db.latest_success()
    box["scenario"] = "weak"
    r = run("retry")
    assert (r["status"], r["outcome"]) == ("failed", "not_passed") and 1 <= r["rounds"] <= 3
    assert db.latest_success() == before and before["run_id"] == good["run_id"]
    assert db.latest_attempt()["run_id"] == r["run_id"]
    v = db.get_data(r["run_id"], "validation")
    assert v["score"] < 30 and v["scores"]["7"] <= 1 and v["stop_reason"]
    for x in v["rounds"]:
        assert {"score_before", "score_after", "fixed", "new_evidence", "rewritten", "remaining", "stop_reason"} <= set(x)
    md = db.report_for_run(r["run_id"])["markdown"]
    assert "**Trạng thái:** KHÔNG ĐẠT" in md and "**Trạng thái:** ĐẠT" not in md


def test_no_repair_round_sets_criterion_10_zero(env, db, cfg):
    _, _, run, box = env
    cfg.max_repair_rounds, box["scenario"] = 0, "weak"
    r = run()
    assert r["outcome"] == "not_passed" and db.get_data(r["run_id"], "validation")["scores"]["10"] == 0


@pytest.mark.parametrize("scenario,text", [("no_sources", "Cổng bằng chứng"), ("network", "Không kết nối")])
def test_fail_closed(env, db, scenario, text):
    _, made, run, box = env
    run()
    before = db.latest_success()
    box["scenario"] = scenario
    r = run("retry")
    assert r["status"] == "failed" and r["outcome"] is None and text in r["error"]
    assert db.latest_success() == before and db.report_for_run(r["run_id"]) is None
    assert len(made) == (3 if scenario == "network" else 2)  # chỉ lỗi mạng được thử lại, đúng một lần


def test_missing_key_fails_closed(cfg, db):
    from app.job_manager import JobManager
    from app.orchestrator import Orchestrator

    cfg.provider = "anthropic"
    jobs = JobManager(cfg, db, Orchestrator(cfg, db))
    r = jobs.execute(db.run(jobs.submit({"action": "run", "command_id": "nokey"})["run_id"]))
    assert r["status"] == "failed" and "Thiếu API key" in r["error"]


def test_budget_stops_with_named_modules(env, db, cfg):
    _, _, run, _ = env
    cfg.max_tokens_per_run = 25_000  # mock dùng 1.500 token mỗi lời gọi, nghiên cứu được 60%
    cfg.research_concurrency = 1
    r = run()
    assert r["status"] == "failed" and "Chạm trần token" in r["error"]


def test_spec_change_used_next_run(env, db, cfg):
    _, _, run, _ = env
    a = run()
    cfg.spec_path.write_text(cfg.spec_path.read_text("utf-8") + "\nGhi chú mới.\n", "utf-8")
    b = run("retry")
    assert a["spec_sha256"] != b["spec_sha256"]
    assert [r["revision"] for r in reversed(db.history())] == [1, 2]


def test_truncated_spec_stops(env, cfg):
    _, made, run, _ = env
    cfg.spec_path.parent.mkdir(parents=True)
    text = cfg.seed_spec_path.read_text("utf-8")
    cfg.spec_path.write_text(text[: text.index("## H-20261124-01")], "utf-8")
    r = run()
    assert r["status"] == "failed" and "thiếu mã" in r["error"] and not made


def test_seed_never_overwrites(cfg):
    cfg.spec_path.parent.mkdir(parents=True)
    cfg.spec_path.write_text("của người dùng", "utf-8")
    assert spec.ensure_seeded(cfg.spec_path, cfg.seed_spec_path) is False and cfg.spec_path.read_text("utf-8") == "của người dùng"


def test_job_retry_reuses_checkpoint(env, db):
    jobs, made, run, box = env

    class Flaky(box["cls"]):
        def structured(self, *a):
            if a[-1] == "front" and not getattr(box, "failed", False) and len(made) == 1:
                raise ProviderError("đứt mạng", retryable=True)
            return super().structured(*a)

    box["cls"] = Flaky
    r = run()
    assert r["status"] == "passed" and len(made) == 2
    assert made[1].calls.count("research") == 0  # không trả tiền nghiên cứu lần hai
    assert json.loads(r["usage"])["requests"] == len(made[0].calls) + len(made[1].calls)


def test_cancel(env, db):
    jobs, made, run, box = env
    gate = threading.Event()

    class Slow(box["cls"]):
        def research(self, *a):
            gate.wait(5)
            return super().research(*a)

    box["cls"] = Slow
    rid = jobs.submit({"action": "run", "command_id": "slow-1"})["run_id"]
    t = threading.Thread(target=lambda: jobs.execute(db.run(rid)))
    t.start()
    while db.run(rid)["status"] != "researching":
        time.sleep(0.01)
    assert jobs.submit({"action": "run", "command_id": "slow-2"})["code"] == "busy"
    assert jobs.submit({"action": "cancel", "command_id": "stop-1"})["accepted"]
    gate.set()
    t.join(10)
    assert db.run(rid)["status"] == "aborted" and db.latest_report() is None


def test_meter_cost():
    from app.config import Config

    m = Meter(Config(model="claude-sonnet-5-6"))
    m.add({"input_tokens": 1_000_000, "output_tokens": 100_000, "searches": 10})
    assert m.cost() == pytest.approx(2 + 1 + 0.1)
    assert Meter(Config(provider="openai")).cost() is None


def test_previous_period_loaded(env, db):
    _, made, run, _ = env
    run()
    seen = []
    orig = MockProvider._plan
    MockProvider._plan = lambda self, p: seen.append(p) or orig(self, p)
    try:
        run("retry")
    finally:
        MockProvider._plan = orig
    assert "Bản phát hành gần nhất" in seen[0] and all(c in seen[0] for c in spec.HANDOFF_CODES)
    assert gates.SUBTITLE in seen[0]


def test_disk_copy_is_complete(env, db):
    _, _, run, _ = env
    run()
    assert not list(db.reports_dir.rglob(".tmp*"))
    assert shutil.disk_usage(db.dir).free > 0


def test_missing_spec_fails_with_instructions(env, cfg):
    _, made, run, _ = env
    cfg.seed_spec_path = cfg.data_dir / "khong-co"
    r = run()
    assert r["status"] == "failed" and "Chép handoff.md" in r["error"] and not made
