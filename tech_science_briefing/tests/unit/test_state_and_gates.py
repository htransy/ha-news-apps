import json

import pytest
from app.state_machine import (
    TERMINAL,
    TRANSITIONS,
    GuardFailed,
    IllegalTransition,
    Phase,
    StateMachine,
    approval_problems,
)
from app.validation.scoring import apply_critic
from helpers import controller, run

P = Phase


@pytest.fixture(scope="module")
def done(tmp_path_factory):
    ctl, _ = controller(tmp_path_factory.mktemp("done"))
    return ctl, run(ctl)


@pytest.fixture
def fresh(tmp_path):
    ctl, _ = controller(tmp_path)
    rid = ctl.db.insert("runs", trigger_type="manual", report_date="2026-12-23",
                        started_at="2026-12-23T00:00:00+00:00", status="precheck", phase="INIT",
                        active=1, dry_run=0, prompt_version="x", software_version="x")
    return ctl.db, rid


def _at(db, rid, phase):
    db.run("UPDATE runs SET phase=? WHERE id=?", phase, rid)
    return StateMachine(db, rid)


def _cover(db, rid, status):
    db.insert("coverage", run_id=rid, group_id="R07", section_id=16, status=status, reason="t",
              source_count=0, primary_source_count=0, last_checked_at="x")


def _score(db, rid, rnd, value=10.0):
    db.run("INSERT INTO scores VALUES (?,?,?,?,?,?,?,?,?)", rid, rnd, value * 5, *([value] * 5), "{}")


def _result(db, rid, rnd, passed=1, severity="INFO"):
    db.insert("validation_results", run_id=rid, round_no=rnd, validator_type="RULE", rule_id="G01",
              passed=passed, severity=severity, message="m")


def test_every_phase_reaches_a_terminal_state():
    for p in Phase:
        assert (p in TERMINAL) == (not TRANSITIONS[p])
        assert p in TERMINAL or {P.FAILED, P.CANCELLED} <= TRANSITIONS[p]


def test_cannot_skip_research(fresh):
    db, rid = fresh
    for bad in (P.DRAFT, P.PUBLISH_APPROVED, P.RENDER):
        with pytest.raises(IllegalTransition):
            StateMachine(db, rid).go(bad)
    assert db.value("SELECT COUNT(*) FROM audit_log WHERE event_type='ILLEGAL_TRANSITION'") == 3


def test_coverage_guard_blocks_draft(fresh):
    db, rid = fresh
    sm = _at(db, rid, P.COVERAGE_CHECK)
    with pytest.raises(GuardFailed):
        sm.go(P.DRAFT)  # chưa có ma trận
    _cover(db, rid, "MISSING_REVIEW")
    with pytest.raises(GuardFailed):
        sm.go(P.DRAFT)
    db.audit(rid, P.COVERAGE_CHECK, "LIMIT_HIT", "TARGETED_ROUNDS")
    sm.go(P.DRAFT)  # chỉ được đi tiếp khi có giới hạn kỹ thuật trong nhật ký
    assert sm.phase is P.DRAFT


def test_failed_round_cannot_skip_remediation(fresh):
    db, rid = fresh
    _cover(db, rid, "SUFFICIENT_EVIDENCE")
    _score(db, rid, 0, 7.0)
    _result(db, rid, 0)
    sm = _at(db, rid, P.VALIDATE)
    with pytest.raises(GuardFailed, match="REMEDIATE_1"):
        sm.go(P.RENDER)
    _score(db, rid, 1, 7.0)
    _result(db, rid, 1)
    sm = _at(db, rid, P.REVALIDATE_1)
    with pytest.raises(GuardFailed, match="REMEDIATE_2"):
        sm.go(P.RENDER)


@pytest.mark.parametrize("break_it", ["score", "sub", "gate", "coverage", "no_gate_rows"])
def test_not_approved_when_any_condition_fails(fresh, break_it):
    db, rid = fresh
    _cover(db, rid, "MISSING_REVIEW" if break_it == "coverage" else "SUFFICIENT_EVIDENCE")
    if break_it == "sub":
        db.run("INSERT INTO scores VALUES (?,0,47.9,7.9,10,10,10,10,'{}')", rid)
    else:
        _score(db, rid, 0, 8.9 if break_it == "score" else 10.0)
    if break_it != "no_gate_rows":
        _result(db, rid, 0, *((0, "BLOCKER") if break_it == "gate" else ()))
    assert len(approval_problems(db, rid)) == 1
    with pytest.raises(GuardFailed):
        _at(db, rid, P.RENDER).go(P.PUBLISH_APPROVED)
    assert db.value("SELECT approved FROM runs WHERE id=?", rid) == 0


def test_critic_can_only_lower_scores():
    raw = dict.fromkeys(("depth", "accuracy", "novelty", "coverage", "practical"), 9.0)
    out = apply_critic(raw, {"depth": -5, "accuracy": 2, "novelty": 99, "coverage": "x"})
    assert out == {"depth": 9.0, "accuracy": 7.0, "novelty": 6.0, "coverage": 9.0, "practical": 9.0}


def test_approved_run_records(done):
    ctl, r = done
    assert (r["status"], r["approved"], r["hard_gate_passed"]) == ("approved", 1, 1)
    rules = {x["rule_id"] for x in ctl.db.all("SELECT rule_id FROM validation_results")}
    assert {f"G{i:02d}" for i in range(1, 19)} <= rules
    assert json.loads(ctl.db.value("SELECT details_json FROM scores"))["thanh_phan"]
