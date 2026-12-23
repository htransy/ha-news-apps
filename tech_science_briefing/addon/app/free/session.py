"""Một lần chạy Miễn phí: đọc RSS và API công khai, chọn tin, dịch, chấm, xuất bản.

Lớp này không nhận và không dùng nhà cung cấp trả phí. Mỗi bước đọc lại dữ liệu từ SQLite nên chạy
tiếp được sau khi app khởi động lại.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import Counter
from typing import TYPE_CHECKING, Any

from ..budget import LLM, Budget, BudgetExceeded
from ..database import utcnow
from ..evidence.store import EvidenceStore
from ..providers.base import ProviderError, Providers
from ..providers.mock import MockFreeAI
from ..reporting import publish
from ..research import classify
from ..research.catalog import GROUPS, RESEARCH_SECTIONS, SECTIONS
from ..research.pipeline import Researcher
from ..research.textproc import same_story
from ..state_machine import TERMINAL, Phase, StateMachine, free_problems
from . import notes as ai_notes
from . import report

if TYPE_CHECKING:
    from ..controller import Controller

LOG = logging.getLogger(__name__)
PER_SECTION, PER_PUBLISHER = 3, 2
BATCH = 15  # số tin mỗi lượt AI: đủ ít lượt mà câu trả lời không bị cắt
RETRY_WAITS = (20, 60, 120)  # giây chờ trước mỗi lần gọi lại khi AI quá tải
# HA_UNREACHABLE gồm cả trường hợp AI treo, không trả lời trong thời hạn.
OVERLOADED = ("HA_HTTP_500", "HA_HTTP_502", "HA_HTTP_503", "HA_HTTP_504", "HA_UNREACHABLE")
P = Phase


class FreeSession:
    def __init__(self, ctl: Controller, rid: int, sm: StateMachine, providers: Providers):
        self.rid, self.sm, self.s, self.db = rid, sm, ctl.settings, ctl.db
        self.ai, self.entities = ctl.ai, ctl.ai_entities()
        if any((providers.search, providers.llm, providers.critic)):
            raise RuntimeError("Chế độ Miễn phí không được dùng nhà cung cấp trả phí")
        if self.s.dry_run:
            self.ai, self.entities = MockFreeAI(), ["ai_task.gia_lap"]
        self.check = ctl._checkpoint
        self.budget = Budget(self.db, rid, self.s)
        self.store = EvidenceStore(self.db, rid, self.s.cache_dir, self.s.active_context_days)
        self.research = Researcher(self.store, self.budget, providers, self.s, self.check)

    async def execute(self) -> None:
        steps = {P.FREE_COLLECT: self._collect, P.FREE_DRAFT: self._draft, P.FREE_RENDER: self._render}
        nxt = {P.INIT: P.LOAD_CONFIG, P.LOAD_CONFIG: P.PRECHECK, P.PRECHECK: P.FREE_COLLECT}
        while (phase := self.sm.phase) not in TERMINAL:
            self.check()
            if phase in nxt:
                self.sm.go(nxt[phase])
            else:
                await steps[phase]()

    # -- Lấy và chọn tin --------------------------------------------------------------
    async def _collect(self) -> None:
        for group in GROUPS:
            self.check()
            try:
                await self.research.collect(group, GROUPS[group].sections)
            except BudgetExceeded as err:
                LOG.warning("%s ở %s", err, group)
        if not self.db.value("SELECT COUNT(*) FROM queries WHERE run_id=? AND status='OK'", self.rid):
            self.sm.go(P.FAILED, "Không đọc được nguồn nào, có thể mất Internet")
            return
        chosen: list[Any] = []
        for section in RESEARCH_SECTIONS:
            self.check()
            chosen += await self._pick(section, chosen)
        if not chosen:
            self.sm.go(P.FAILED, "Không có tin mới nào trong 3 ngày")
            return
        with self.db.tx():
            self.db.run("DELETE FROM evidence WHERE run_id=?", self.rid)
            for c in chosen:
                self.db.insert(
                    "evidence", run_id=self.rid, group_id=c["group_id"], section_id=c["section_id"],
                    source_id=c["source_id"], entity_name="", kind="news", claim=c["title"],
                    verification_status="PARTIAL", novelty_status="NEW",
                    freshness=classify.freshness(c["source_date"], self.store.now),
                    confidence=c["priority"] / 10)
        self.sm.go(P.FREE_DRAFT)

    async def _pick(self, section: int, taken: list[Any]) -> list[Any]:
        """Tin tốt nhất của một lĩnh vực, bỏ tin lặp, không để một nơi phát hành chiếm hết."""
        out: list[Any] = []
        for _ in range(3):  # tin bị loại sau khi mở trang gốc thì lấy tin kế tiếp thay vào
            pubs = Counter(c["publisher"] for c in out)
            batch: list[Any] = []
            for r in self.db.all(
                    "SELECT * FROM candidates WHERE run_id=? AND section_id=? AND status IN "
                    "('NEW','FETCHED') AND published_at IS NOT NULL ORDER BY priority DESC, id",
                    self.rid, section):
                if len(out) + len(batch) >= PER_SECTION:
                    break
                if any(r["id"] == c["id"] for c in out) or pubs[r["publisher"]] >= PER_PUBLISHER:
                    continue
                if classify.is_filler(r["title"]):
                    self.store.set_candidate(r["id"], "REJECTED", "Quảng cáo hoặc bài tổng hợp")
                elif self.store.is_repeat(r["title"], r["canonical_url"]):
                    self.store.set_candidate(r["id"], "REJECTED", "Đã đưa trong 15 ngày gần nhất")
                elif any(same_story(r["title"], c["title"]) for c in (*taken, *out, *batch)):
                    self.store.set_candidate(r["id"], "REJECTED", "Trùng với tin đã chọn")
                else:
                    pubs[r["publisher"]] += 1
                    batch.append(r)
            if not batch:
                break
            await self.research._gather([self._open(r) for r in batch if r["status"] == "NEW"])
            for r in batch:
                row = self.db.one("SELECT c.*, s.published_at source_date FROM candidates c JOIN sources s "
                                  "ON s.id=c.source_id WHERE c.id=? AND c.status='FETCHED'", r["id"])
                if row and classify.freshness(row["source_date"], self.store.now) in ("H24", "D3"):
                    out.append(row)
        return out

    async def _open(self, r: Any) -> None:
        """Mở trang gốc để kiểm ngày; không mở được thì vẫn dùng đoạn trích của RSS hoặc API."""
        with contextlib.suppress(BudgetExceeded):
            await self.research._open(r)
        if self.db.value("SELECT status FROM candidates WHERE id=?", r["id"]) not in ("NEW", "FETCH_FAILED"):
            return
        with self.db.tx():
            sid = self.store.save_source(
                url=r["url"], title=r["title"], publisher=r["publisher"] or r["canonical_url"].split("/")[2],
                kind=r["source_type"], published=r["published_at"],
                text=f"{r['title']}\n{r['snippet'] or ''}", http_status=0)
            self.store.set_candidate(r["id"], "FETCHED", source_id=sid)

    def items(self) -> list[dict[str, Any]]:
        out = []
        for e in self.store.evidence():
            src = self.db.one("SELECT s.content_hash, s.canonical_url, c.snippet FROM sources s JOIN "
                              "candidates c ON c.source_id=s.id AND c.run_id=? WHERE s.id=?",
                              self.rid, e["source_id"])
            assert src is not None
            # Đoạn trích của RSS thường gọn và đúng ý hơn phần đầu của trang gốc.
            brief, body = src["snippet"] or "", self.store.source_text(src["content_hash"])
            out.append({**e, "text": f"{brief}\n{body}" if len(brief) >= 150 else body,
                        "canonical_url": src["canonical_url"], "section": SECTIONS[e["section_id"]]})
        return out

    # -- AI miễn phí ---------------------------------------------------------------------
    async def _pause(self, seconds: int) -> None:
        for _ in range(seconds):  # từng giây một để nút Hủy vẫn có tác dụng ngay
            self.check()
            await asyncio.sleep(1)

    async def _draft(self) -> None:
        items = self.items()
        dropped: Counter[str] = Counter()
        limits: list[str] = []
        used: list[str] = []
        failed: Counter[str] = Counter()

        def drop(why: str) -> None:
            dropped[why] += 1

        patient = True  # chỉ kiên nhẫn chờ một lần mỗi bản tin, để AI hết lượt không kéo dài cả buổi

        async def ask(task: str, prompt: str) -> dict[str, Any]:
            nonlocal patient
            errors: dict[str, str] = {}  # lỗi gần nhất của từng AI trong lượt này
            answer: dict[str, Any] = {}
            for wait in (0, *(RETRY_WAITS if patient else ())):
                if wait:
                    LOG.warning("AI quá tải khi %s, thử lại sau %d giây", task.lower(), wait)
                    await self._pause(wait)
                for ent in self.entities:
                    if failed[ent] >= 2 or errors.get(ent, OVERLOADED[0]) not in OVERLOADED:
                        continue
                    self.check()
                    try:
                        self.budget.take(LLM)
                        assert self.ai is not None
                        answer = ai_notes.parse(await self.ai.ask(ent, task, prompt))
                    except BudgetExceeded:
                        break
                    except ProviderError as err:  # AI hết lượt không được làm mất bản tin
                        errors[ent] = err.code
                        self.db.audit(self.rid, P.FREE_DRAFT, "LLM_ERROR", err.code, entity=ent, step=task)
                        continue
                    errors.pop(ent, None)
                    if ent not in used:
                        used.append(ent)
                    break
                if answer or not set(errors.values()) & set(OVERLOADED):
                    break
            else:
                patient = False
            for ent, code in errors.items():
                failed[ent] += 1
                limits.append(f"{ent} lỗi {code} khi {task.lower()}")
            return answer

        vi: dict[str, dict[str, str]] = {}
        points: list[dict[str, Any]] = []
        outlook: list[dict[str, Any]] = []
        if self.ai is None or not self.entities:
            limits.append("Chưa chọn AI miễn phí: tin giữ nguyên ngôn ngữ gốc, không có tóm tắt")
        else:
            for n in range(0, len(items), BATCH):
                part = items[n:n + BATCH]
                vi |= ai_notes.read_items(await ask("Dịch tin KHCN", ai_notes.translate_prompt(part)),
                                          part, drop)
            if vi:
                by_ref = {i["ref"]: i for i in items}
                data = await ask("Tổng hợp tin KHCN", ai_notes.overview_prompt(items, vi))
                points = ai_notes.read_points(data.get("diem_chinh"), by_ref, vi, 6, 1, drop)
                outlook = ai_notes.read_points(data.get("nhan_dinh"), by_ref, vi, 3, 2, drop)
        self.db.save_artifact(self.rid, "free_notes", {
            "items": vi, "points": points, "outlook": outlook, "dropped": dropped,
            "limits": list(dict.fromkeys(limits)), "model": ", ".join(used)})
        self.sm.go(P.FREE_RENDER)

    # -- Chấm và xuất bản -------------------------------------------------------------------
    async def _render(self) -> None:
        items, notes = self.items(), self.db.load_artifact(self.rid, "free_notes")
        checks = report.evaluate(self.store, items, notes)
        with self.db.tx():
            self.db.run("DELETE FROM validation_results WHERE run_id=?", self.rid)
            for c in checks:
                self.db.insert(
                    "validation_results", run_id=self.rid, round_no=0, validator_type="FREE",
                    rule_id=c["rule"], passed=int(c["ok"]),
                    severity="BLOCKER" if c["required"] else "MAJOR", message=f"{c['name']}: {c['detail']}")
            self.db.run("UPDATE runs SET score_total=?, hard_gate_passed=? WHERE id=?",
                        sum(c["ok"] for c in checks), int(all(c["ok"] for c in checks if c["required"])),
                        self.rid)
            self.db.save_artifact(self.rid, "free_checks", checks)
            self.db.audit(self.rid, P.FREE_RENDER, "VALIDATED",
                          f"{sum(c['ok'] for c in checks)}/{len(checks)} tiêu chí miễn phí",
                          finished=utcnow(), dropped=json.dumps(notes["dropped"], ensure_ascii=False))
        problems = free_problems(self.db, self.rid)
        model = report.build(self.store, self.s.tz, items, notes, checks, problems)
        paths = publish.write_files(self.s.reports_dir, self.rid, model)
        self.check()
        with self.db.tx():
            publish.register(self.db, self.s.reports_dir, self.rid, model, paths, not problems)
        self.sm.go(P.PUBLISH_LIMITED if problems else P.PUBLISH_APPROVED, "; ".join(problems))
        publish.update_latest(self.s.reports_dir, self.rid, model, paths)
