"""Tiện ích dùng chung cho kiểm thử."""

import asyncio
import json

from app.config import Settings
from app.controller import Controller
from app.database import Database
from app.providers.mock import MockWorld, mock_free_providers, mock_providers


def settings(tmp_path, **kw):
    """Chế độ thật (dry_run=False) nhưng provider giả lập, để kiểm thử cả phần so trùng."""
    base = {"data_dir": tmp_path, "llm_provider": "anthropic", "llm_api_key": "sk-test-secret",
            "llm_model": "test-model", "max_runs_per_day": 99}
    return Settings(**{**base, **kw})


def controller(tmp_path, world=None, *, search=True, mode="paid", ai=None, **kw):
    s = settings(tmp_path, **kw)
    w = world or MockWorld()
    ctl = Controller(s, Database(s.db_path), lambda x: mock_free_providers(w) if x.free else
                     mock_providers(w, search=search), ai=ai)
    ctl.db.set_state("mode", mode)
    return ctl, w


def run(ctl, trigger="manual"):
    async def go():
        rid = ctl.start(trigger)
        await ctl.task
        return rid
    rid = asyncio.run(go())
    return ctl.db.one("SELECT * FROM runs WHERE id=?", rid)


def phases(db, rid):
    return [r["phase"] for r in db.all(
        "SELECT phase FROM audit_log WHERE run_id=? AND event_type='TRANSITION' ORDER BY id", rid)]


def events(db, rid, kind):
    return [(r["message"], json.loads(r["details_json"])) for r in db.all(
        "SELECT * FROM audit_log WHERE run_id=? AND event_type=? ORDER BY id", rid, kind)]


def report_model(ctl, rid):
    row = ctl.db.one("SELECT * FROM reports WHERE run_id=?", rid)
    return json.loads((ctl.settings.reports_dir / row["json_path"]).read_text(encoding="utf-8"))


def report_md(ctl, rid):
    row = ctl.db.one("SELECT * FROM reports WHERE run_id=?", rid)
    return (ctl.settings.reports_dir / row["markdown_path"]).read_text(encoding="utf-8")


def phase(ctl):
    return ctl.db.value("SELECT phase FROM runs ORDER BY id DESC LIMIT 1")


class EditedWorld(MockWorld):
    """Cho phép sửa kết quả và trang gốc của một mục: edit(hit, html) -> html."""

    def __init__(self, section, edit):
        super().__init__()
        self.section, self.edit = section, edit

    def hits(self, query, api):
        out = super().hits(query, api)
        for h in out:
            if f"/{self.section}/" in h.url:
                self.pages[h.url] = self.edit(h, self.pages[h.url])
        return out
