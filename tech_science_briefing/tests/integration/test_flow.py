"""Luồng nghiên cứu và khắc phục, chạy cả bộ điều phối thật với provider giả lập."""


from app.providers.base import ProviderError
from app.providers.mock import MockWorld
from helpers import controller, events, phase, phases, report_md, run


def test_01_enough_sources_first_pass(tmp_path):
    ctl, _ = controller(tmp_path)
    r = run(ctl)
    p = phases(ctl.db, r["id"])
    assert (r["status"], p[-1]) == ("approved", "PUBLISH_APPROVED")
    assert not {"TARGETED_RESEARCH_1", "REMEDIATE_1"} & set(p)
    assert [x for x in p if x.startswith("RESEARCH_")] == [f"RESEARCH_R0{i}" for i in range(1, 9)]


def test_02_missing_r07_triggers_targeted_research(tmp_path):
    w = MockWorld()
    ctl, _ = controller(tmp_path, w)
    w.hit_count = lambda g, s, q: 0 if g == "R07" and phase(ctl) == "RESEARCH_R07" else 3
    r = run(ctl)
    p = phases(ctl.db, r["id"])
    assert p.index("TARGETED_RESEARCH_1") < p.index("COVERAGE_CHECK_1") < p.index("DRAFT")
    assert "R07/16" in events(ctl.db, r["id"], "COVERAGE_GAP")[0][0]
    assert r["status"] == "approved"


def test_03_missing_r06_reaches_round_two(tmp_path):
    w = MockWorld()
    ctl, _ = controller(tmp_path, w)
    down = ProviderError("NETWORK")
    w.search_error = lambda q: down if phase(ctl) != "REMEDIATE_2" and _group(q) == "R06" else None
    r = run(ctl)
    p = phases(ctl.db, r["id"])
    assert {"REMEDIATE_1", "REVALIDATE_1", "REMEDIATE_2", "REVALIDATE_2"} <= set(p)
    assert ctl.db.value("SELECT COUNT(*) FROM evidence WHERE remediation_round=2 AND group_id='R06'")
    assert not ctl.db.value("SELECT COUNT(*) FROM coverage WHERE status='MISSING_REVIEW'")


def _group(query):
    from app.providers.mock import _section_of
    return _section_of(query)[0]


def test_04_search_rate_limited(tmp_path):
    w = MockWorld()
    w.search_error = lambda q: ProviderError("RATE_LIMITED") if _group(q) in ("R01", "R04") else None
    ctl, _ = controller(tmp_path, w)
    r = run(ctl)
    assert r["status"] == "limited"
    assert ctl.db.value("SELECT COUNT(*) FROM queries WHERE error_code='RATE_LIMITED'") > 1
    assert events(ctl.db, r["id"], "LIMIT_HIT")
    assert "THIẾU RÀ SOÁT" in report_md(ctl, r["id"])


def test_05_llm_unavailable(tmp_path):
    w = MockWorld()
    w.llm_error = lambda purpose, n: ProviderError("AUTH_OR_FORBIDDEN")
    ctl, _ = controller(tmp_path, w)
    r = run(ctl)
    assert r["status"] == "failed"
    assert "LLM_UNAVAILABLE" in r["failure_reason"]
    assert not ctl.db.value("SELECT COUNT(*) FROM reports")


def test_05b_critic_unavailable_is_never_approved(tmp_path):
    w = MockWorld()
    w.llm_error = lambda purpose, n: ProviderError("AUTH_OR_FORBIDDEN") if purpose == "critic" else None
    ctl, _ = controller(tmp_path, w)
    r = run(ctl)
    assert r["status"] == "limited"
    assert ctl.db.value("SELECT COUNT(*) FROM validation_results WHERE rule_id='G17' AND passed=0")
