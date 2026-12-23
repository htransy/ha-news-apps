"""Bộ điều phối: chạy từng giai đoạn, khóa chạy, hủy an toàn, phục hồi sau khởi động lại."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from .budget import LLM, SEARCH, Budget, BudgetExceeded, limits_hit
from .config import Settings
from .database import Database, utcnow
from .evidence.coverage import section_status, update_coverage
from .evidence.store import EvidenceStore, clean_cache
from .free.session import FreeSession
from .providers.base import ProviderError, Providers
from .providers.factory import build_providers
from .providers.ha_ai import ENTITY
from .reporting import publish
from .reporting.draft import Drafter, drop_claims, empty_draft
from .reporting.render import CRITERIA_LABELS, ReportBuilder, to_markdown
from .research.catalog import COVERAGE_PAIRS, GROUPS, RESEARCH_SECTIONS, SCIENCE_SECTIONS
from .research.pipeline import FATAL, Researcher
from .research.prompts import CRITERIA
from .state_machine import (
    FREE_MAX,
    MIN_SUBSCORE,
    TERMINAL,
    Phase,
    StateMachine,
    approval_problems,
    round_passed,
)
from .validation.claims import audit_draft
from .validation.critic import run_critic
from .validation.gates import Validator
from .validation.scoring import apply_critic, raw_scores, save_scores
from .version import PROMPT_VERSION, SOFTWARE_VERSION

LOG = logging.getLogger(__name__)
MAX_TARGETED_LOOPS = 3
MAX_RESUMES = 2
REMEDIATION_SEARCHES = 6  # lượt tra cứu để dành cho hai vòng khắc phục bắt buộc
MIN_SAFE_EVIDENCE = 5  # dưới mức này không có nội dung tối thiểu để xuất bản
P = Phase


class Cancelled(Exception):
    pass


MODES = {"free": "Miễn phí", "paid": "Có phí"}


class RunRejected(RuntimeError):
    """Không tạo lần chạy mới. Lý do hiển thị cho người dùng."""


class Controller:
    def __init__(self, settings: Settings, db: Database,
                 providers_factory: Callable[[Settings], Providers] = build_providers,
                 ai: Any = None):
        self.ai = ai  # AI Task của Home Assistant, chỉ dùng ở chế độ Miễn phí
        self.settings, self.db, self.providers_factory = settings, db, providers_factory
        self.listeners: list[Callable[[], None]] = []
        self.task: asyncio.Task[None] | None = None
        self._cancel = False

    # -- Trạng thái chung ----------------------------------------------------------
    def notify(self) -> None:
        for fn in self.listeners:
            try:
                fn()
            except Exception:
                LOG.exception("Lỗi khi phát trạng thái")

    @property
    def active_run(self) -> sqlite3.Row | None:
        return self.db.one("SELECT * FROM runs WHERE active=1")

    @property
    def enabled(self) -> bool:
        return self.db.get_state("enabled", "1") == "1"

    def set_enabled(self, value: bool) -> None:
        self.db.set_state("enabled", "1" if value else "0")
        self.notify()

    # -- Chế độ Miễn phí / Có phí ------------------------------------------------------
    @property
    def mode(self) -> str:
        return "paid" if self.db.get_state("mode", "free") == "paid" else "free"

    def set_mode(self, mode: str) -> None:
        """Đổi chế độ cho các lần chạy sau. Lần đang chạy giữ chế độ đã ghim lúc bắt đầu."""
        if mode not in MODES:
            raise ValueError(mode)
        if mode == "paid" and (problems := self.settings.problems()):
            self.notify()  # để công tắc trong Home Assistant trượt về vị trí cũ
            raise RunRejected("Chưa bật được chế độ Có phí. " + " ".join(problems))
        if mode != self.mode:
            self.db.set_state("mode", mode)
            self.db.audit(None, "IDLE", "MODE_CHANGED", f"Chuyển sang chế độ {MODES[mode]}")
        self.notify()

    def problems(self, mode: str | None = None) -> list[str]:
        return self.settings.problems() if (mode or self.mode) == "paid" else []

    def ai_entities(self) -> list[str]:
        """AI Task đã chọn, theo thứ tự dùng: chính rồi dự phòng."""
        return [x for x in self.db.get_state("free_ai").split(",") if x]

    def set_ai(self, entities: list[str]) -> None:
        chosen = list(dict.fromkeys(x for x in entities if x))
        if len(chosen) > 2 or not all(ENTITY.fullmatch(x) for x in chosen):
            raise ValueError("ai_task")
        self.db.set_state("free_ai", ",".join(chosen))
        self.db.audit(None, "IDLE", "FREE_AI_CHANGED", ", ".join(chosen) or "Không dùng AI")
        self.notify()

    def set_schedule(self, hhmmss: str) -> None:
        datetime.strptime(hhmmss, "%H:%M:%S")
        self.db.set_state("schedule", hhmmss)
        self.notify()

    def next_run(self) -> str | None:
        """Home Assistant là bộ lập lịch; add-on chỉ tính giờ để hiển thị."""
        raw = self.db.get_state("schedule")
        if not raw or not self.enabled:
            return None
        now = datetime.now(self.settings.tz)
        t = datetime.strptime(raw, "%H:%M:%S").time()
        at = datetime.combine(now.date(), t, self.settings.tz)
        return (at if at > now else at + timedelta(days=1)).isoformat()

    # -- Bắt đầu, hủy, phục hồi ------------------------------------------------------
    def start(self, trigger: str) -> int:
        """Tạo lần chạy. Khóa bằng chỉ mục duy nhất trong SQLite nên không thể chạy chồng."""
        if trigger == "scheduled" and not self.enabled:
            raise RunRejected("Lịch chạy đang tắt")
        mode = self.mode
        if problems := self.problems(mode):
            raise RunRejected(" ".join(problems))
        now = datetime.now(self.settings.tz)
        today = now.date().isoformat()
        count = self.db.value("SELECT COUNT(*) FROM runs WHERE report_date=? AND dry_run=? "
                              "AND mode=?", today, int(self.settings.dry_run), mode)
        if not self.settings.dry_run and count >= self.settings.max_runs_per_day:
            raise RunRejected(f"Đã chạy {count} lần hôm nay, đạt giới hạn max_runs_per_day")
        try:
            with self.db.tx():
                rid = self.db.insert(
                    "runs", trigger_type=trigger, report_date=today, started_at=utcnow(),
                    status="precheck", phase=P.INIT, active=1, mode=mode,
                    dry_run=int(self.settings.dry_run), prompt_version=PROMPT_VERSION,
                    software_version=SOFTWARE_VERSION)
                self.db.audit(rid, P.INIT, "RUN_CREATED", f"Kích hoạt: {trigger}, chế độ {MODES[mode]}")
        except sqlite3.IntegrityError as err:
            raise RunRejected("Đang có một lần chạy khác") from err
        self._launch(rid)
        return rid

    def _launch(self, rid: int) -> None:
        self._cancel = False
        self.task = asyncio.get_running_loop().create_task(self._guarded(rid))
        self.notify()

    def cancel(self) -> bool:
        """Yêu cầu dừng ở điểm an toàn kế tiếp, không cắt ngang transaction."""
        run = self.active_run
        if run is None:
            return False
        self._cancel = True
        self.db.audit(run["id"], run["phase"], "CANCEL_REQUESTED", "Người dùng yêu cầu hủy")
        return True

    def recover(self) -> int | None:
        """Sau khởi động lại: tiếp tục nếu còn trong hạn, nếu không thì đánh dấu thất bại."""
        run = self.active_run
        if run is None:
            return None
        rid = run["id"]
        age = datetime.now(UTC) - datetime.fromisoformat(run["started_at"])
        reason = ""
        if age.total_seconds() > self.settings.max_runtime_minutes * 60:
            reason = "INTERRUPTED: quá thời gian tối đa khi add-on khởi động lại"
        elif run["resume_count"] >= MAX_RESUMES:
            reason = f"INTERRUPTED: đã khởi động lại {MAX_RESUMES} lần trong cùng lần chạy"
        elif bool(run["dry_run"]) != self.settings.dry_run or self.problems(run["mode"]):
            reason = "INTERRUPTED: cấu hình đã thay đổi"
        if reason:
            StateMachine(self.db, rid).go(P.FAILED, reason)
            self.notify()
            return None
        with self.db.tx():
            self.db.run("UPDATE runs SET resume_count=resume_count+1 WHERE id=?", rid)
            self.db.run("UPDATE queries SET status='ERROR', error_code='INTERRUPTED' "
                        "WHERE run_id=? AND status='RUNNING'", rid)
            self.db.audit(rid, run["phase"], "RESUMED", f"Tiếp tục từ {run['phase']}")
        self._launch(rid)
        return rid

    def _checkpoint(self) -> None:
        if self._cancel:
            raise Cancelled

    async def _guarded(self, rid: int) -> None:
        sm = StateMachine(self.db, rid, lambda _p: self.notify())
        providers: Providers | None = None
        try:
            free = self.db.value("SELECT mode FROM runs WHERE id=?", rid) == "free"
            providers = self.providers_factory(self.settings.for_free() if free else self.settings)
            await (FreeSession if free else RunSession)(self, rid, sm, providers).execute()
        except Cancelled:
            sm.go(P.CANCELLED, "Người dùng hủy")
        except asyncio.CancelledError:
            raise  # add-on đang tắt: giữ nguyên trạng thái để recover() xử lý
        except Exception as err:
            LOG.exception("Lần chạy %s thất bại", rid)
            if sm.phase not in TERMINAL:
                sm.go(P.FAILED, f"{type(err).__name__}: {err}"[:300])
        finally:
            if providers:
                await providers.close()
            clean_cache(self.settings.cache_dir, self.settings.source_cache_days)
            self.notify()

    async def shutdown(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    # -- Ảnh chụp trạng thái cho MQTT và giao diện --------------------------------------
    def snapshot(self) -> dict[str, Any]:
        db = self.db
        run = db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
        done = db.one("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1")
        report = db.one("SELECT p.*, r.dry_run FROM reports p JOIN runs r ON r.id=p.run_id "
                        "ORDER BY p.id DESC LIMIT 1")
        out: dict[str, Any] = {
            "status": run["status"] if run else "idle", "phase": run["phase"] if run else "IDLE",
            "running": bool(run and run["active"]), "enabled": self.enabled,
            "run_id": run["id"] if run else None,
            "started_at": run["started_at"] if run else None,
            "dry_run": bool(run and run["dry_run"]),
            "last_run": done["finished_at"] if done else None, "next_run": self.next_run(),
            "score": done["score_total"] if done else None,
            "approved": bool(done and done["approved"] and not done["dry_run"]),
            "last_error": (done["failure_reason"] or "")[:250] if done else "",
            "report_date": report["report_date"] if report else None,
            "version": SOFTWARE_VERSION, "criteria": {}, "groups": {}, "sections": {},
            "mode": self.mode, "run_mode": run["mode"] if run else self.mode, "checks": [],
            "score_max": FREE_MAX if (done["mode"] if done else self.mode) == "free" else 50,
            "coverage": None, "usage": {}, "sources": 0, "evidence": 0, "hard_gate": None,
        }
        if problems := self.problems():
            out["last_error"] = " ".join(problems)[:250]
        if run is None:
            return out
        rid = run["id"]
        if run["mode"] == "free":
            self._free_snapshot(rid, out)
        else:
            out["criteria"] = {CRITERIA_LABELS[c]: run[f"score_{c}"] for c in CRITERIA}
            out["checks"] = [[k, f"{v:g}/10", v >= MIN_SUBSCORE] for k, v in out["criteria"].items()
                             if v is not None]
        out["hard_gate"] = run["hard_gate_passed"]
        rows = db.all("SELECT group_id, section_id, status FROM coverage WHERE run_id=?", rid)
        if rows:
            out["coverage"] = round(
                100 * sum(r["status"] != "MISSING_REVIEW" for r in rows) / len(rows))
            for g in GROUPS:
                states = [r["status"] for r in rows if r["group_id"] == g]
                ok = sum(s != "MISSING_REVIEW" for s in states)
                out["groups"][g] = f"{ok}/{len(states)}"
            out["sections"] = {str(k): v["status"] for k, v in section_status(db, rid).items()}
        out["usage"] = {r["kind"]: [r["used"], r["limit_value"]]
                        for r in db.all("SELECT * FROM usage WHERE run_id=?", rid)}
        out["sources"] = db.value("SELECT COUNT(DISTINCT source_id) FROM candidates "
                                  "WHERE run_id=?", rid)
        out["evidence"] = db.value("SELECT COUNT(*) FROM evidence WHERE run_id=?", rid)
        return out

    def _free_snapshot(self, rid: int, out: dict[str, Any]) -> None:
        for r in self.db.all("SELECT message, passed FROM validation_results WHERE run_id=? AND "
                             "validator_type='FREE' ORDER BY id", rid):
            name, _, detail = r["message"].partition(": ")
            out["checks"].append([name, detail, bool(r["passed"])])
        rows = self.db.all("SELECT group_id, section_id, COUNT(*) n FROM evidence WHERE run_id=? "
                           "GROUP BY group_id, section_id", rid)
        if rows:
            found = {r["section_id"]: r["n"] for r in rows}
            out["coverage"] = round(100 * len(found) / len(RESEARCH_SECTIONS))
            out["groups"] = {g: f"{sum(r['n'] for r in rows if r['group_id'] == g)} tin" for g in GROUPS}
            out["sections"] = {str(s): f"{found.get(s, 0)} tin" for s in RESEARCH_SECTIONS}

    def history(self, limit: int = 7) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.all(
            "SELECT id, report_date, status, score_total, dry_run, mode, finished_at FROM runs "
            "WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT ?", limit)]


class RunSession:
    """Một lần chạy. Mỗi bước đọc trạng thái từ SQLite nên chạy lại được sau khi gián đoạn."""

    def __init__(self, ctl: Controller, rid: int, sm: StateMachine, providers: Providers):
        self.ctl, self.rid, self.sm, self.pv = ctl, rid, sm, providers
        self.s, self.db = ctl.settings, ctl.db
        self.check = ctl._checkpoint
        self.budget = Budget(self.db, rid, self.s)
        self.store = EvidenceStore(self.db, rid, self.s.cache_dir, self.s.active_context_days)
        self.research = Researcher(self.store, self.budget, providers, self.s, self.check)
        self.builder = ReportBuilder(self.store, self.s.tz, self.s.active_context_days)

    def _reserve(self, share: float) -> int:
        return int(self.s.max_llm_calls * share)

    async def execute(self) -> None:
        steps = {
            P.INIT: self._simple(P.LOAD_CONFIG), P.LOAD_CONFIG: self._simple(P.PRECHECK),
            P.PRECHECK: self._precheck,
            P.COVERAGE_CHECK: self._coverage, P.TARGETED_RESEARCH_1: self._targeted,
            P.COVERAGE_CHECK_1: self._coverage, P.DRAFT: self._draft,
            P.CLAIM_AUDIT: self._claim_audit,
            P.VALIDATE: lambda: self._validate(0), P.REMEDIATE_1: lambda: self._remediate(1),
            P.REVALIDATE_1: lambda: self._validate(1), P.REMEDIATE_2: lambda: self._remediate(2),
            P.REVALIDATE_2: lambda: self._validate(2), P.RENDER: self._render,
        }
        while (phase := self.sm.phase) not in TERMINAL:
            self.check()
            if phase.startswith("RESEARCH_"):
                await self._group(phase)
            else:
                await steps[phase]()

    def _simple(self, nxt: Phase) -> Callable[[], Any]:
        async def step() -> None:
            self.sm.go(nxt)
        return step

    async def _precheck(self) -> None:
        if self.pv.search is None:
            self.db.audit(self.rid, P.PRECHECK, "SEARCH_DISABLED",
                          "Chỉ dùng RSS và API chính thức, độ bao phủ giảm")
        if self.pv.llm is None:
            self.sm.go(P.FAILED, "Chưa cấu hình mô hình AI")
            return
        if self.pv.critic is not None and self.pv.critic_same_model:
            self.db.audit(self.rid, P.PRECHECK, "CRITIC_SAME_MODEL",
                          "Phản biện là lượt riêng nhưng dùng cùng mô hình với bước soạn")
        self.sm.go(P.RESEARCH_R01)

    # -- Nghiên cứu ----------------------------------------------------------------------
    async def _group(self, phase: Phase) -> None:
        group = phase.removeprefix("RESEARCH_")
        try:
            await self.research.research(group, llm_reserve=self._reserve(.45))
        except BudgetExceeded as err:
            LOG.warning("%s ở %s", err, group)
        update_coverage(self.db, self.rid)
        order = list(GROUPS)
        i = order.index(group) + 1
        self.sm.go(P(f"RESEARCH_{order[i]}") if i < len(order) else P.COVERAGE_CHECK)

    async def _coverage(self) -> None:
        missing = update_coverage(self.db, self.rid)
        loops = self.db.value("SELECT COUNT(*) FROM audit_log WHERE run_id=? AND "
                              "event_type='TRANSITION' AND phase='TARGETED_RESEARCH_1'", self.rid)
        if missing and loops >= MAX_TARGETED_LOOPS:
            self.budget.hit("TARGETED_ROUNDS", used=loops, limit=MAX_TARGETED_LOOPS)
        stop = {"TARGETED_ROUNDS", "SEARCH_RESERVE", "QUERY_POOL_EXHAUSTED", "RUNTIME", "LLM_UNAVAILABLE"}
        if missing and not limits_hit(self.db, self.rid) & stop:
            self.db.audit(self.rid, self.sm.phase, "COVERAGE_GAP",
                          ", ".join(f"{g}/{s}" for g, s in missing))
            self.sm.go(P.TARGETED_RESEARCH_1)
        else:
            self.sm.go(P.DRAFT)

    async def _fill(self, pairs: list[tuple[str, int]], rnd: int, reserve: int,
                    max_queries: int, queries_each: int = 2) -> bool:
        """Nghiên cứu bù cho các cặp (nhóm, mục). Trả về True nếu có hành động thật."""
        before = (self.db.value("SELECT COUNT(*) FROM queries WHERE run_id=?", self.rid),
                  self.budget.used(LLM))
        searches = self.db.value("SELECT COUNT(*) FROM queries WHERE run_id=? AND kind<>'FEED'",
                                 self.rid)
        by_group: dict[str, list[int]] = {}
        for g, s in pairs:
            by_group.setdefault(g, []).append(s)
        for g, secs in by_group.items():
            self.check()
            spent = self.db.value("SELECT COUNT(*) FROM queries WHERE run_id=? AND kind<>'FEED'",
                                  self.rid) - searches
            try:
                await self.research.research(g, sections=tuple(secs), rnd=rnd,
                                             max_queries=max(0, min(queries_each * len(secs),
                                                                    max_queries - spent)),
                                             llm_reserve=reserve)
            except BudgetExceeded as err:
                LOG.warning("%s khi rà bổ sung %s", err, g)
                break
        after = (self.db.value("SELECT COUNT(*) FROM queries WHERE run_id=?", self.rid),
                 self.budget.used(LLM))
        return after != before

    async def _targeted(self) -> None:
        missing = [(r["group_id"], r["section_id"]) for r in self.db.all(
            "SELECT group_id, section_id FROM coverage WHERE run_id=? AND "
            "status='MISSING_REVIEW'", self.rid)]
        left = self.budget.remaining(SEARCH) - REMEDIATION_SEARCHES
        if left <= 0:
            self.budget.hit("SEARCH_RESERVE", used=self.budget.used(SEARCH),
                            reserved=REMEDIATION_SEARCHES)
        elif not await self._fill(missing, 0, self._reserve(.3), left):
            self.budget.hit("QUERY_POOL_EXHAUSTED",
                            missing=[f"{g}/{s}" for g, s in missing],
                            search_used=self.budget.used(SEARCH))
        self.sm.go(P.COVERAGE_CHECK_1)

    # -- Soạn và kiểm toán -----------------------------------------------------------------
    async def _ai(self, job: Any, what: str) -> bool:
        try:
            await job
            return True
        except BudgetExceeded as err:
            LOG.warning("%s khi %s", err, what)
        except ProviderError as err:
            self.db.audit(self.rid, self.sm.phase, "LLM_ERROR", err.code, step=what)
            if err.code in FATAL:
                self.budget.hit("LLM_UNAVAILABLE", error=err.code)
        return False

    async def _draft(self) -> None:
        if self.db.value("SELECT COUNT(*) FROM evidence WHERE run_id=?",
                         self.rid) < MIN_SAFE_EVIDENCE:
            hits = ", ".join(sorted(limits_hit(self.db, self.rid))) or "không có"
            self.sm.go(P.FAILED, "Không đủ bằng chứng tối thiểu để xuất bản. "
                                 f"Giới hạn đã chạm: {hits}")
            return
        assert self.pv.llm is not None
        draft = empty_draft()
        drafter = Drafter(self.store, self.budget, self.pv.llm)
        await self._ai(drafter.sections(draft, set(range(4, 19))), "soạn các mục")
        self.check()
        await self._ai(drafter.synthesis(draft), "tổng hợp")
        drafter.fallback_summary(draft)
        self.db.save_artifact(self.rid, "draft", draft)
        self.sm.go(P.CLAIM_AUDIT)

    async def _claim_audit(self) -> None:
        problems = audit_draft(self.db, self.rid, 0, self.db.load_artifact(self.rid, "draft"),
                               self.store.evidence())
        self.db.audit(self.rid, P.CLAIM_AUDIT, "CLAIMS_AUDITED",
                      f"{len(problems)} tuyên bố có lỗi")
        self.sm.go(P.VALIDATE)

    async def _validate(self, rnd: int) -> None:
        update_coverage(self.db, self.rid)
        draft, evidence = self.db.load_artifact(self.rid, "draft"), self.store.evidence()
        problems = audit_draft(self.db, self.rid, rnd, draft, evidence)
        critic: dict[str, Any] | None = None
        if self.pv.critic is not None:
            async def job() -> None:
                nonlocal critic
                assert self.pv.critic is not None
                critic = await run_critic(self.pv.critic, self.budget, draft, evidence)
            await self._ai(job(), "phản biện")
        self.check()
        raw, info = raw_scores(self.db, self.rid, rnd, draft, evidence)
        final = apply_critic(raw, critic["deductions"] if critic else {})
        markdown = to_markdown(self.builder.build(draft, False, []))
        with self.db.tx():
            total = save_scores(self.db, self.rid, rnd, final, raw, info,
                                critic["deduction_reason"] if critic and raw != final else "")
            failures = Validator(self.store, rnd).run(draft, markdown, evidence, problems, critic)
            hard = not any(f["severity"] in ("BLOCKER", "CRITICAL") for f in failures)
            self.db.run("UPDATE runs SET hard_gate_passed=? WHERE id=?", int(hard), self.rid)
            self.db.save_artifact(self.rid, f"failures_{rnd}", failures)
            self.db.audit(self.rid, self.sm.phase, "VALIDATED",
                          f"Vòng {rnd}: {total}/50, cổng cứng {'đạt' if hard else 'không đạt'}",
                          failures=len(failures))
        if rnd == 2 or round_passed(self.db, self.rid, rnd):
            self.sm.go(P.RENDER)
            return
        if rnd >= self.s.max_remediation_rounds:
            self.budget.hit("REMEDIATION_ROUNDS", limit=self.s.max_remediation_rounds)
        try:
            self.budget.check_runtime()
            if self.budget.remaining(LLM) <= 0:
                self.budget.hit(LLM, used=self.budget.used(LLM))
        except BudgetExceeded:
            pass
        if limits_hit(self.db, self.rid) & {LLM, "RUNTIME", "LLM_UNAVAILABLE",
                                            "REMEDIATION_ROUNDS"}:
            self.sm.go(P.RENDER, "Không thể khắc phục tiếp vì đã chạm giới hạn có nhật ký")
        else:
            self.sm.go(P(f"REMEDIATE_{rnd + 1}"))

    # -- Khắc phục ----------------------------------------------------------------------------
    def _gaps(self, failures: list[dict[str, Any]], score: sqlite3.Row) -> list[tuple[str, int]]:
        """Các cặp cần nghiên cứu thêm: mục thiếu trước, rồi mục khoa học chưa đủ bằng chứng."""
        rows = {(r["group_id"], r["section_id"]): r["status"] for r in self.db.all(
            "SELECT * FROM coverage WHERE run_id=?", self.rid)}
        gaps = [k for k, v in rows.items() if v == "MISSING_REVIEW"]
        weak = min(score["depth"], score["accuracy"], score["coverage"]) < MIN_SUBSCORE
        if weak or (score["total"] < 45 and not gaps):
            thin = [k for k in COVERAGE_PAIRS if rows.get(k) == "REVIEWED_NO_QUALIFYING_NEWS"]
            thin.sort(key=lambda k: k[1] not in SCIENCE_SECTIONS)
            gaps += thin[:5]
        flagged = {f["section"] for f in failures if f["rule"] in ("G04", "G06", "G09", "G10")}
        gaps += [k for k in COVERAGE_PAIRS if k[1] in flagged and k not in gaps][:2]
        return gaps

    async def _remediate(self, rnd: int) -> None:
        assert self.pv.llm is not None
        failures = self.db.load_artifact(self.rid, f"failures_{rnd - 1}")
        score = self.db.one("SELECT * FROM scores WHERE run_id=? AND round_no=?",
                            self.rid, rnd - 1)
        assert score is not None
        low = [CRITERIA_LABELS[c] for c in CRITERIA if score[c] < MIN_SUBSCORE]
        before = {e["id"] for e in self.store.evidence()}

        gaps = self._gaps(failures, score)
        if gaps:
            left = self.budget.remaining(SEARCH)
            await self._fill(gaps, rnd, min(4, self.budget.remaining(LLM) // 2),
                             (left + 1) // 2 if rnd == 1 else left)
        self.check()
        update_coverage(self.db, self.rid)

        draft = self.db.load_artifact(self.rid, "draft")
        fresh = {e["section_id"] for e in self.store.evidence() if e["id"] not in before}
        bad = {f["section"] for f in failures if f["ref"] and f["severity"] != "MINOR"
               and not f["ref"].startswith("E")}
        rewrite = (fresh | bad) & set(range(4, 19))
        feedback = self._feedback(failures, low)
        drafter = Drafter(self.store, self.budget, self.pv.llm)
        done: set[int] = set()

        async def redo() -> None:
            done.update(await drafter.sections(draft, rewrite, feedback))
        if rewrite:
            await self._ai(redo(), "viết lại các mục")
        # Luôn tổng hợp lại: các mục 1, 3, 19, 20 phải theo bằng chứng và lỗi mới nhất.
        if await self._ai(drafter.synthesis(draft, feedback), "tổng hợp lại"):
            done |= {1, 3, 19, 20}
        for s in sorted(done):
            self.db.audit(self.rid, self.sm.phase, "SECTION_REWRITTEN", f"Mục {s}")

        dropped = 0
        if rnd == 2:  # vòng cuối: tuyên bố vẫn không có căn cứ thì loại hẳn
            still = audit_draft(self.db, self.rid, rnd, draft, self.store.evidence())
            dropped = drop_claims(draft, set(still))
        drafter.fallback_summary(draft)
        self.db.save_artifact(self.rid, "draft", draft)
        # Chỉ ghi mã cổng và mục, không chép lại câu lỗi vào báo cáo.
        errors = sorted({f"{f['severity']} {f['rule']}" + (f" ở mục {f['section']}"
                                                           if f["section"] else "")
                         for f in failures}) + [f"Điểm thấp: {x}" for x in low]
        self.db.audit(self.rid, self.sm.phase, "REMEDIATION_DONE", f"Vòng {rnd}",
                      errors_before=len(failures) + len(low), errors=errors[:30],
                      dropped=dropped, researched=[f"{g}/{s}" for g, s in gaps])
        self.sm.go(P(f"REVALIDATE_{rnd}"))

    @staticmethod
    def _feedback(failures: list[dict[str, Any]], low: list[str]) -> str:
        lines = [f"- Mục {f['section'] or 'chung'}: {f['message']}" for f in failures
                 if f["severity"] != "MINOR"][:25]
        lines += [f"- Tiêu chí còn thấp: {x}" for x in low]
        return "\n\nLỗi của bản trước cần sửa triệt để:\n" + "\n".join(lines) if lines else ""

    # -- Xuất bản -----------------------------------------------------------------------------
    def _learn(self) -> None:
        """Bài học chỉ rút từ nhật ký thật của lần chạy này."""
        if self.db.value("SELECT COUNT(*) FROM lessons WHERE evidence_run_id=?", self.rid):
            return
        rows = self.db.all(
            "SELECT q.query_text, q.group_id, q.status, q.result_count, q.error_code, "
            "(SELECT COUNT(*) FROM evidence e JOIN candidates c ON c.source_id=e.source_id AND "
            "c.run_id=e.run_id WHERE c.query_id=q.id) ev FROM queries q WHERE q.run_id=? "
            "ORDER BY ev DESC", self.rid)

        def add(kind: str, group: str | None, pattern: str, action: str) -> None:
            self.db.insert("lessons", lesson_type=kind, group_id=group, pattern=pattern,
                           validated_action=action, evidence_run_id=self.rid, created_at=utcnow())

        best = [r for r in rows if r["ev"]][:6]
        for r in best:
            add("SUCCESS", r["group_id"], r["query_text"], f"Cho {r['ev']} bằng chứng hợp lệ")
        for r in [r for r in rows if r["status"] == "ERROR" or not r["result_count"]][:6]:
            add("FAILURE", r["group_id"], r["query_text"],
                f"Lỗi {r['error_code']}" if r["error_code"] else "Không có kết quả")
        fixed = self.db.value("SELECT COUNT(*) FROM audit_log WHERE run_id=? AND "
                              "event_type='EXTRACTION_CORRECTED'", self.rid)
        if fixed:
            add("CORRECTION", None, "Trích xuất bằng AI",
                f"Mã kiểm chứng phải sửa hoặc loại dữ liệu ở {fixed} lô nguồn")

    async def _render(self) -> None:
        draft = self.db.load_artifact(self.rid, "draft")
        evidence = self.store.evidence()
        last = self.db.value("SELECT MAX(round_no) FROM scores WHERE run_id=?", self.rid)
        problems = approval_problems(self.db, self.rid)
        if problems:
            # Bản chưa đạt vẫn không được in tuyên bố thiếu căn cứ.
            bad = {r["claim_key"] for r in self.db.all(
                "SELECT claim_key FROM claims WHERE run_id=? AND round_no=? AND "
                "audit_result<>'PASS'", self.rid, last)}
            if bad:
                n = drop_claims(draft, bad)
                self.db.audit(self.rid, P.RENDER, "UNSUPPORTED_CLAIMS_REMOVED",
                              f"Loại {n} tuyên bố trước khi in")
        with self.db.tx():
            self._learn()
        model = self.builder.build(draft, not problems, problems)
        paths = publish.write_files(self.s.reports_dir, self.rid, model)
        self.check()
        with self.db.tx():
            publish.register(self.db, self.s.reports_dir, self.rid, model, paths, not problems)
            self.db.save_artifact(self.rid, "final_draft", draft)
        LOG.info("Đã dựng báo cáo %s, %d bằng chứng", paths["md"].name, len(evidence))
        self.sm.go(P.PUBLISH_LIMITED if problems else P.PUBLISH_APPROVED, "; ".join(problems))
        publish.update_latest(self.s.reports_dir, self.rid, model, paths)
