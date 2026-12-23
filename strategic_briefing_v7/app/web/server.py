"""Dashboard Ingress. Chỉ nhận kết nối từ cổng Ingress của Supervisor; mọi lệnh đổi trạng thái cần mã CSRF."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from aiohttp import web

from .. import __version__
from ..config import EDITABLE, Config, validate_edit
from ..job_manager import JobManager
from ..modes import LABELS, ModeSwitch
from ..research.modules import DATA
from ..storage import Storage, max_score
from ..util import REDACTOR, dumps, to_local
from ..validation.gates import CRITERIA, PASS_SCORE
from .render import STATIC, report_body, toc_html

log = logging.getLogger("web")
INGRESS_PEERS = {"172.30.32.2"}
e = html.escape
STATUS_VI = {
    "idle": "Chưa chạy",
    "queued": "Đang xếp hàng",
    "loading_spec": "Nạp đặc tả",
    "planning": "Lập kế hoạch",
    "researching": "Nghiên cứu",
    "normalizing": "Chuẩn hóa",
    "drafting": "Soạn nháp",
    "validating": "Kiểm định",
    "repairing": "Sửa",
    "publishing": "Xuất bản",
    "passed": "ĐẠT",
    "failed": "Không thành công",
    "aborted": "Bị dừng",
    "not_passed": "KHÔNG ĐẠT",
}
AI_LABELS = {"free_ai_entity": "AI tóm tắt", "free_ai_fallback": "AI dự phòng"}
HA_ENTITIES = {
    "enabled": ("input_boolean", "strategic_briefing_v7_enabled"),
    "run_time": ("input_datetime", "strategic_briefing_v7_run_time"),
    "notify_on_success": ("input_boolean", "strategic_briefing_v7_notify_on_success"),
    "notify_on_failure": ("input_boolean", "strategic_briefing_v7_notify_on_failure"),
}


def badge(kind: str, text: str | None = None) -> str:
    return f'<span class="badge b-{e(kind)}">{e(text or STATUS_VI.get(kind, kind))}</span>'


def outcome_badge(r: dict[str, Any]) -> str:
    kind = r.get("outcome") if r.get("report_id") else ("aborted" if r["status"] == "aborted" else "failed")
    label = {"failed": "THẤT BẠI", "aborted": "BỊ DỪNG"}.get(kind or "", None)
    return badge(kind or "failed", label) + (badge("test", "KIỂM THỬ") if r.get("is_test") else "")


def tbl(head: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return f'<p class="muted">{e(empty)}</p>'
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join(f"<th>{e(h)}</th>" for h in head)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        + "</tbody></table></div>"
    )


def duration(run: dict[str, Any]) -> int | None:
    from datetime import datetime

    from ..util import iso

    if not run.get("started_at"):
        return None
    return int((datetime.fromisoformat(run.get("finished_at") or iso()) - datetime.fromisoformat(run["started_at"])).total_seconds())


def dur_text(s: int | None) -> str:
    return "Chưa có" if s is None else f"{s // 60} phút {s % 60:02d} giây"


class Dashboard:
    def __init__(
        self,
        cfg: Config,
        storage: Storage,
        jobs: JobManager,
        ha: Any = None,
        ready: Any = None,
        allow_peers: set[str] | None = None,
        modes: ModeSwitch | None = None,
        on_config: Callable[[], None] = lambda: None,
    ) -> None:
        self.modes, self.on_config = modes or ModeSwitch(cfg, storage), on_config
        self.cfg, self.db, self.jobs, self.ha = cfg, storage, jobs, ha
        self.ready_check = ready or (lambda: {})
        self.peers = INGRESS_PEERS if allow_peers is None else allow_peers
        self.csrf = secrets.token_urlsafe(24)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.guard], client_max_size=64 * 1024)
        app.add_routes(
            [
                web.get("/health", self.health),
                web.get("/ready", self.ready),
                web.get("/", self.home),
                web.get("/report", self.report),
                web.get("/report/{id:\\d+}", self.report),
                web.get("/history", self.history),
                web.get("/evidence", self.evidence),
                web.get("/evidence/{run}", self.evidence),
                web.get("/config", self.config),
                web.get("/log", self.logs),
                web.get("/api/status", self.api_status),
                web.get("/api/source/{run}/{sid}", self.api_source),
                web.get("/download/{id:\\d+}", self.download),
                web.post("/api/command", self.api_command),
                web.post("/api/config", self.api_config),
                web.static("/static", STATIC),
            ]
        )
        return app

    @web.middleware
    async def guard(self, req: web.Request, handler: Any) -> web.StreamResponse:
        if req.path not in ("/health", "/ready"):
            if req.remote not in self.peers:
                raise web.HTTPForbidden(text="Chỉ truy cập qua Home Assistant Ingress")
            if req.method not in ("GET", "HEAD") and not secrets.compare_digest(req.headers.get("X-CSRF", ""), self.csrf):
                raise web.HTTPForbidden(text="Thiếu mã xác thực thao tác")
        resp = await handler(req)
        resp.headers.update(
            {
                "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                "base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
        )
        if not req.path.startswith("/static"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # --- khung trang ---
    def page(self, req: web.Request, title: str, body: str, active: str) -> web.Response:
        root = req.headers.get("X-Ingress-Path", "")
        root = root if re.fullmatch(r"/[\w/\-]*", root) else ""
        nav = "".join(
            f'<a href="{h}"{" class=on aria-current=page" if k == active else ""}>{t}</a>'
            for k, h, t in (
                ("home", "./", "Tổng quan"),
                ("report", "report", "Bản tin"),
                ("history", "history", "Lịch sử"),
                ("evidence", "evidence", "Bằng chứng và HANDOFF"),
                ("config", "config", "Cấu hình"),
            )
        )
        return web.Response(
            content_type="text/html",
            text=(
                f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><base href="{e(root)}/">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="csrf" content="{self.csrf}">'
                f'<title>{e(title)}</title><link rel="stylesheet" href="static/style.css?v={__version__}"><script src="static/app.js?v={__version__}" defer></script></head>'
                f'<body><header class="top"><nav>{nav}</nav></header><main id="top">{body}</main><dialog id="dlg"></dialog><div id="toast" role="status"></div></body></html>'
            ),
        )

    def state(self) -> dict[str, Any]:
        run = self.db.latest_attempt() or {}
        ok, last = self.db.latest_success(), self.db.latest_report()
        keep = ("run_id", "report_date", "status", "progress", "detail", "provider", "model", "score", "rounds", "outcome", "error", "spec_sha256", "spec_version", "cost_usd")
        rep = lambda r: {k: r[k] for k in ("id", "report_date", "revision", "score", "outcome")} | {"max_score": max_score(r)} if r else None  # noqa: E731
        return {
            "latest_attempt": {
                **{k: run.get(k) for k in keep},
                "status": run.get("status", "idle"),
                "started": to_local(run.get("started_at")),
                "duration_s": duration(run) if run else None,
                "usage": json.loads(run["usage"]) if run.get("usage") else {},
                "max_score": max_score(run),
            },
            "latest_success": rep(ok),
            "latest_report": rep(last),
        }

    def mode_switch(self) -> str:
        """Thanh trượt Miễn phí / Có phí, cùng thiết kế với app Bản tin Khoa Học Công Nghệ."""
        now = self.cfg.mode
        notes = {"free": "RSS và số liệu công khai, 10 tiêu chí riêng", "paid": f"API key riêng, theo handoff.md, chuẩn {PASS_SCORE}/30"}
        sides = "".join(f'<button type="button" data-mode="{k}" aria-pressed="{str(k == now).lower()}"><b>{LABELS[k]}</b><small>{notes[k]}</small></button>' for k in LABELS)
        hint = "" if self.modes.paid_provider() else "Chưa có API key trả phí nên chưa bật được Có phí."
        return (
            f'<div class="mode" id="mode" data-mode="{now}" role="group" aria-label="Chế độ bản tin"><span class="thumb" aria-hidden="true"></span>{sides}</div>'
            f'<p id="mode-message" class="muted" role="status">{hint}</p>'
        )

    async def ai_picker(self) -> str:
        if self.cfg.mode != "free":
            return ""
        known = await self.ha.ai_entities() if self.ha else []
        out = ""
        for k, label in AI_LABELS.items():
            cur = getattr(self.cfg, k)
            opts = "".join(f'<option value="{e(o)}"{" selected" if o == cur else ""}>{e(o) or "Không dùng"}</option>' for o in dict.fromkeys(["", *known, cur]))
            out += f'<label><span>{label}</span><select name="{k}">{opts}</select></label>'
        return (
            f'<section><h2>AI miễn phí để tóm tắt</h2><form data-config="app" class="inline">{out}<button>Lưu</button></form>'
            '<p class="muted">Lấy từ AI Task có sẵn trong Home Assistant, app không giữ key. Không chọn thì bản tin vẫn có tin và số liệu, chỉ thiếu tóm tắt. Chỉ gửi tiêu đề, trích đoạn RSS và số liệu công khai, không gửi danh mục. '
            "Với Google AI: chỉ thật sự miễn phí khi key thuộc project chưa bật thanh toán, app không tự kiểm tra được.</p></section>"
        )

    def free_checks(self, run_id: str) -> str:
        marks = "".join(
            f'<li class="{"ok" if c["ok"] else "warn"}"><b>{"Đạt" if c["ok"] else "Chưa đạt"}</b><span>{e(c["name"])}{" (bắt buộc)" if c["required"] else ""}</span><small>{e(c["detail"])}</small></li>'
            for c in self.db.get_data(run_id, "validation", {}).get("checks", [])
        )
        return f'<section><h2>10 tiêu chí bản Miễn phí</h2><ul class="checks">{marks}</ul></section>' if marks else ""

    async def home(self, req: web.Request) -> web.Response:
        s = await asyncio.to_thread(self.state)
        a, ok, last = s["latest_attempt"], s["latest_success"], s["latest_report"]
        active = a["status"] not in ("idle", "passed", "failed", "aborted")
        warn = ""
        if a["status"] in ("failed", "aborted"):
            head = "Lần chạy gần nhất ra bản KHÔNG ĐẠT" if a["outcome"] == "not_passed" else "Lần chạy gần nhất thất bại"
            warn = f'<section class="alert"><strong>{head}</strong><p>{e(a["error"] or "")}</p></section>'

        def link(r: dict[str, Any] | None, none: str) -> str:
            return f'<a href="report/{r["id"]}">{e(r["report_date"])}, bản {r["revision"]}, {r["score"]}/{r["max_score"]}</a>' if r else e(none)

        free = self.cfg.mode == "free"
        if not self.cfg.spec_path.exists():
            warn += '<section class="alert"><strong>Chưa có đặc tả handoff.md</strong><p>Bản Miễn phí vẫn chạy nhưng thiếu mục danh mục; bản Có phí không chạy được. Chép tệp vào app_configs/&lt;tên app&gt;/strategic_briefing_v7/handoff.md trên Home Assistant.</p></section>'
        if not free and not self.cfg.api_key():
            warn += f'<section class="alert"><strong>Chưa có API key cho {e(self.cfg.provider)}</strong><p>Nhập ở tab Cấu hình của add-on trong Home Assistant.</p></section>'
        cost = "0 USD (chế độ Miễn phí)" if a["provider"] == "free" else "Không rõ giá model" if a["cost_usd"] is None else f"{a['cost_usd']:.2f} USD (ước tính)"
        facts = [
            ("Ngày báo cáo", e(a["report_date"] or "Chưa có")),
            ("Bắt đầu", e(a["started"] or "Chưa có")),
            ("Thời lượng", dur_text(a["duration_s"])),
            ("Chế độ lần chạy này", {"free": "Miễn phí", "mock": "Chạy thử", None: "Chưa có", "": "Chưa có"}.get(a["provider"], "Có phí")),
            ("AI đã dùng", e(a["model"])) if a["provider"] == "free" else ("Nhà cung cấp và model", e(f"{a['provider']} / {a['model']}" if a["provider"] else "Chưa có")),
            ("Điểm chất lượng", f"{a['score']}/{a['max_score']}" if a["score"] is not None else "Chưa có"),
            ("Số vòng sửa", str(a["rounds"] or 0)),
            ("Chi phí", cost if a["run_id"] else "Chưa có"),
            ("Token", f"{sum(v for k, v in a['usage'].items() if k.endswith('tokens')):,}".replace(",", ".")),
            ("handoff.md", f'{e(a["spec_version"] or "")} <code title="{e(a["spec_sha256"] or "")}">{e((a["spec_sha256"] or "chưa nạp")[:16])}</code>'),
        ]
        if a["provider"] == "free":  # các mục chỉ có nghĩa với bản Có phí
            facts = [f for f in facts if f[0] not in ("handoff.md", "Token", "Số vòng sửa")]
        body = (
            f'{self.mode_switch()}<section class="status" id="live" data-active="{int(active)}"><div class="row"><h1>Bản tin chiến lược</h1>'
            f"{badge(a['outcome'] if a['outcome'] and not active else a['status'])}</div>"
            f'<div class="bar"><progress id="bar" max="100" value="{a["progress"] or 0}"></progress><span id="pct">{a["progress"] or 0}%</span></div>'
            f'<p id="detail" class="muted">{e(a["detail"] or "")}</p>'
            f'<div class="actions"><button data-cmd="run"{" disabled" if active else ""}>Chạy ngay</button>'
            f'<button class="ghost" data-cmd="retry" data-confirm="Chạy lại sẽ tạo bản sửa đổi mới{"" if free else " và tốn thêm chi phí"}. Tiếp tục?"{" disabled" if active else ""}>Chạy lại</button>'
            f'<button class="ghost" data-cmd="cancel"{"" if active else " disabled"}>Dừng</button><a class="btn ghost" href="log">Xem log</a></div></section>{warn}'
            f'<section class="pair"><div><h2>Bản ĐẠT gần nhất</h2><p>{link(ok, "Chưa có bản nào đạt")}</p></div>'
            f"<div><h2>Bản phát hành gần nhất</h2><p>{link(last, 'Chưa có')} {badge(last['outcome']) if last else ''}</p></div></section>"
            '<section><h2>Lần chạy gần nhất</h2><dl class="facts">'
            + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts)
            + "</dl></section>"
            + (await asyncio.to_thread(self.free_checks, a["run_id"]) if a["provider"] == "free" and a["run_id"] else "")
            + await self.ai_picker()
        )
        return self.page(req, "Bản tin chiến lược", body, "home")

    async def report(self, req: web.Request) -> web.Response:
        rid = req.match_info.get("id")
        r = await asyncio.to_thread(lambda: self.db.report(int(rid)) if rid else (self.db.latest_success() or self.db.latest_report()))
        if not r:
            if rid:
                raise web.HTTPNotFound(text="Không có báo cáo này")
            return self.page(req, "Bản tin", "<section><h1>Chưa có bản tin</h1><p>Bấm Chạy ngay ở trang Tổng quan để tạo bản đầu tiên.</p></section>", "report")
        body, toc = await asyncio.to_thread(report_body, r["markdown"])
        here = f"report/{r['id']}"
        menu = toc_html(toc, here)
        bar = (
            f'<div class="meta">{outcome_badge({**r, "report_id": r["id"], "status": ""})}<span>{e(r["report_date"])}, bản {r["revision"]}</span><span>{"Miễn phí" if r["provider"] == "free" else "Có phí"}</span><span>{r["score"]}/{max_score(r)}</span>'
            f'<a href="evidence/{e(r["run_id"])}">Bằng chứng</a><a href="download/{r["id"]}">Tải Markdown</a></div>'
        )
        return self.page(
            req,
            r["markdown"].split("\n", 1)[0],
            (
                f'<div class="reader" data-run="{e(r["run_id"])}"><nav class="toc" aria-label="Mục lục"><details open><summary>Mục lục</summary>{menu}</details></nav>'
                f'<article class="report">{bar}{body}</article></div><div class="jump"><button data-jump="-1" title="Phần trước">Trước</button>'
                '<button data-jump="1" title="Phần sau">Sau</button><button data-jump="0" title="Về đầu trang">Đầu trang</button></div>'
            ),
            "report",
        )

    async def history(self, req: web.Request) -> web.Response:
        q, st = req.query.get("q", "")[:100], req.query.get("status", "")
        rows = await asyncio.to_thread(self.db.history, q, st)
        opts = "".join(
            f'<option value="{v}"{" selected" if v == st else ""}>{t}</option>'
            for v, t in (("", "Mọi trạng thái"), ("passed", "ĐẠT"), ("not_passed", "KHÔNG ĐẠT"), ("failed", "Thất bại hoặc bị dừng"))
        )
        out = tbl(
            ["Ngày", "Trạng thái", "Bản", "Điểm", "Vòng sửa", "Bắt đầu", "Thời lượng", "Chi phí", ""],
            [
                [
                    e(r["report_date"]),
                    outcome_badge(r),
                    str(r["revision"] or ""),
                    f"{r['score']}/{max_score(r)}" if r["score"] is not None else "",
                    str(r["rounds"]),
                    e(to_local(r["started_at"])),
                    dur_text(duration(r)),
                    "" if r["cost_usd"] is None else f"{r['cost_usd']:.2f} USD",
                    f'<a href="report/{r["report_id"]}">Mở</a>' if r["report_id"] else f'<span class="muted">{e((r["error"] or "")[:160])}</span>',
                ]
                for r in rows
            ],
            "Không có lần chạy nào khớp bộ lọc.",
        )
        return self.page(
            req,
            "Lịch sử",
            (
                f'<section><h1>Lịch sử</h1><form class="filter" action="history" method="get"><input type="search" name="q" value="{e(q)}" placeholder="Từ khóa trong bản tin" aria-label="Từ khóa">'
                f'<select name="status" aria-label="Trạng thái">{opts}</select><button>Lọc</button></form>{out}</section>'
            ),
            "history",
        )

    async def evidence(self, req: web.Request) -> web.Response:
        run_id = req.match_info.get("run")
        if not run_id:
            rep = self.db.latest_report() or next((r for r in self.db.history() if r["report_id"]), None)
            run_id = rep["run_id"] if rep else None
        run = self.db.run(run_id) if run_id else None
        if not run:
            return self.page(req, "Bằng chứng", "<section><h1>Bằng chứng và HANDOFF</h1><p>Chưa có báo cáo nào để đối chiếu.</p></section>", "evidence")
        src, ev, va, ho = await asyncio.to_thread(lambda: [self.db.get_data(run_id, k, d) for k, d in (("sources", []), ("evidence", {}), ("validation", {}), ("handoff", {}))])
        if va.get("mode") == "free":
            return self.free_evidence(req, run, src, va)
        by = {s["id"]: s for s in src}
        types = {"official": "Chính thức", "primary": "Nguồn gốc", "secondary": "Thứ cấp"}
        sup = {"number_found": "Số có trên trang", "not_found": "CHƯA đối chiếu được số", "text": "Có nội dung trang", "url_only": "Chỉ có URL"}

        def ext(sid: str) -> str:
            s = by.get(sid)
            return f'<a class="cite" data-source="{e(sid)}" href="{e(s["url"])}" target="_blank" rel="noopener noreferrer">{e(sid)}</a>' if s else e(sid)

        sev = {"critical": "Trọng yếu", "major": "Lớn", "minor": "Nhỏ"}
        blocks = [
            (
                "handoff",
                "11 mã HANDOFF",
                tbl(
                    ["Mã", "Trạng thái", "Ưu tiên", "Bằng chứng", "Còn thiếu", "Quyết định"],
                    [
                        [
                            e(r["code"]),
                            badge({"HOÀN THÀNH": "passed", "CHƯA HOÀN THÀNH": "failed"}.get(r["status"], "not_passed"), r["status"]),
                            e(r["priority"]),
                            e(r["evidence"]),
                            e(r["remaining"]),
                            e(r["decision"]),
                        ]
                        for r in ho.get("rows", [])
                    ],
                    "Chưa có đối chiếu.",
                ),
            ),
            (
                "rounds",
                "Các vòng kiểm định",
                tbl(
                    ["Vòng", "Điểm trước", "Điểm sau", "Lỗi đã sửa", "Bằng chứng mới", "Phần viết lại", "Lỗi còn lại", "Lý do dừng"],
                    [
                        [
                            e(f"{r['label']} {r['round'] or ''}"),
                            str(r["score_before"] if r["score_before"] is not None else ""),
                            str(r["score_after"]),
                            e("; ".join(r["fixed"])) or "Không",
                            str(len(r["new_evidence"])),
                            ", ".join(map(str, r["rewritten"])),
                            str(len(r["remaining"])),
                            e(r["stop_reason"]),
                        ]
                        for r in va.get("rounds", [])
                    ],
                    "Chưa có vòng nào.",
                ),
            ),
            (
                "scores",
                "Điểm từng tiêu chí",
                tbl(
                    ["Tiêu chí", "Điểm", "Trần do cổng", "Nhận xét kiểm định"],
                    [[e(f"{c}. {CRITERIA[c - 1]}"), str(va["scores"][str(c)]), str(va["caps"].get(str(c), "")), e(va["reasons"].get(str(c), ""))] for c in range(1, 11)]
                    if va
                    else [],
                    "Chưa chấm.",
                ),
            ),
            (
                "issues",
                "Lỗi còn tồn",
                tbl(
                    ["Mức", "Phần", "Mã", "Nội dung", "Phát hiện bởi"],
                    [[sev[i["severity"]], str(i["part"]), e(i["code"]), e(i["message"]), "Mã" if i["source"] == "code" else "Kiểm định viên"] for i in va.get("issues", [])],
                    "Không còn lỗi.",
                ),
            ),
            (
                "missing",
                "Dữ liệu còn thiếu",
                tbl(
                    ["Dữ liệu", "Đã đủ ba hướng", "Các hướng đã thử", "Lý do", "Tác động"],
                    [
                        [
                            e(m["label"]),
                            "Có" if m["proven"] else "Chưa",
                            "<br>".join(e(f"{a['direction']}. {a['method']}: {a['result']}") for a in m["attempts"]),
                            e(m["reason"]),
                            e(m["impact"]),
                        ]
                        for m in ev.get("missing", [])
                        if not m["resolved"]
                    ],
                    "Không có dữ liệu thiếu.",
                ),
            ),
            (
                "conflicts",
                "Xung đột nguồn",
                tbl(
                    ["Dữ liệu", "Các giá trị", "Trạng thái", "Giải thích"],
                    [
                        [
                            e(c["label"]),
                            "<br>".join(f"{v['value']:g}: " + " ".join(map(ext, v["sources"])) for v in c["values"]),
                            "Đã xử lý" if c["resolved"] else "Chưa xử lý",
                            e(c["explanation"]),
                        ]
                        for c in ev.get("conflicts", [])
                    ],
                    "Không có xung đột.",
                ),
            ),
            (
                "ledger",
                f"Sổ bằng chứng ({len(ev.get('evidence', []))})",
                tbl(
                    ["Mã", "Dữ liệu", "Nội dung", "Giá trị", "Ngày", "Nguồn", "Đối chiếu", "Tin cậy"],
                    [
                        [
                            e(x["evidence_id"]),
                            e(DATA[x["data_key"]].label if x["data_key"] in DATA else x["subject"]),
                            e(x["claim"]),
                            e(f"{x['value']} {x['unit']}"),
                            e(x["event_date"]),
                            ext(x["source_id"]),
                            e(sup.get(x["support"], "")),
                            {"high": "Cao", "medium": "Trung bình", "low": "Thấp"}[x["confidence"]],
                        ]
                        for x in ev.get("evidence", [])
                    ],
                    "Trống.",
                ),
            ),
            (
                "rejected",
                f"Bằng chứng bị loại ({len(ev.get('rejected', []))})",
                tbl(["Mô-đun", "Lý do", "Nội dung"], [[e(x["module"]), e(x["reason"]), e(str(x["item"].get("claim", ""))[:300])] for x in ev.get("rejected", [])], "Không có."),
            ),
            (
                "sources",
                f"Sổ nguồn ({len(src)})",
                tbl(
                    ["Mã", "Tiêu đề", "Nhà xuất bản", "Loại", "Công bố", "Truy cập", "Ghi chú"],
                    [
                        [
                            ext(s["id"]),
                            e(s["title"]),
                            e(s["publisher"]),
                            types[s["source_type"]],
                            e(s["published_at"]),
                            e(to_local(s["accessed_at"])),
                            e("; ".join(filter(None, ["Khả nghi" if s["suspicious"] else "", f"Trùng nội dung {s['duplicate_of']}" if s["duplicate_of"] else "", s["check"]]))),
                        ]
                        for s in src
                    ],
                    "Trống.",
                ),
            ),
        ]
        body = (
            f'<section data-run="{e(run_id)}"><h1>Bằng chứng và HANDOFF</h1><p class="muted">Lần chạy {e(run_id)}, ngày {e(run["report_date"])}</p>'
            + "".join(f'<details{" open" if k in ("handoff", "rounds", "issues") else ""} id="{k}"><summary>{e(t)}</summary>{b}</details>' for k, t, b in blocks)
            + "</section>"
        )
        return self.page(req, "Bằng chứng và HANDOFF", body, "evidence")

    def free_evidence(self, req: web.Request, run: dict[str, Any], src: list[dict[str, Any]], va: dict[str, Any]) -> web.Response:
        checks = [[e(c["name"]), "Có" if c["required"] else "", badge("passed" if c["ok"] else "not_passed"), e(c["detail"])] for c in va["checks"]]
        link = lambda s: f'<a class="cite" data-source="{e(s["id"])}" href="{e(s["url"])}" target="_blank" rel="noopener noreferrer">{e(s["id"])}</a>'  # noqa: E731
        rows = [[link(s), e(s["title"]), e(s["publisher"]), e(s["published_at"]), e(s["check"])] for s in src]
        gaps = [*va["missing"], *va["limits"]]
        body = (
            f'<section data-run="{e(run["run_id"])}"><h1>Bằng chứng bản miễn phí</h1><p class="muted">Lần chạy {e(run["run_id"])}, ngày {e(run["report_date"])}, {va["score"]}/{va["max"]}</p>'
            f"<details open><summary>Bộ tiêu chí miễn phí</summary>{tbl(['Tiêu chí', 'Bắt buộc', 'Kết quả', 'Chi tiết'], checks, '')}</details>"
            f"<details open><summary>Dữ liệu còn thiếu</summary>{tbl(['Nội dung'], [[e(g)] for g in gaps], 'Không có.')}</details>"
            f"<details open><summary>Nguồn ({len(src)})</summary>{tbl(['Mã', 'Tiêu đề', 'Nơi đăng', 'Công bố', 'Ghi chú'], rows, 'Trống.')}</details></section>"
        )
        return self.page(req, "Bằng chứng bản miễn phí", body, "evidence")

    async def config(self, req: web.Request) -> web.Response:
        c = self.cfg.public()
        labels = {
            "provider": "Nhà cung cấp",
            "model": "Model",
            "effort": "Mức suy luận",
            "max_repair_rounds": "Số vòng sửa tối đa",
            "request_timeout_s": "Timeout mỗi lời gọi (giây)",
            "max_cost_usd": "Trần chi phí mỗi lần chạy (USD, 0 là không giới hạn)",
            "retention_days": "Giữ dữ liệu thô của lần chạy lỗi (ngày, 0 là mãi mãi)",
        }
        fields = []
        for k, rule in EDITABLE.items():
            if k in AI_LABELS:
                continue
            if k == "provider" and c[k] not in rule:
                continue  # đang chạy mock: bấm Lưu không được âm thầm đổi nhà cung cấp
            if isinstance(rule, tuple) and isinstance(rule[0], str):
                inp = f'<select name="{k}">' + "".join(f"<option{' selected' if o == c[k] else ''}>{o}</option>" for o in rule) + "</select>"
            elif rule is str:
                inp = f'<input name="{k}" value="{e(self.cfg.model)}" placeholder="Mặc định: {e(self.cfg.effective_model())}">'
            else:
                inp = f'<input name="{k}" type="number" min="{rule[1]}" max="{rule[2]}" step="{"0.5" if rule[0] is float else "1"}" value="{c[k]}">'
            fields.append(f"<label><span>{labels[k]}</span>{inp}</label>")
        ha = await self.ha.read(HA_ENTITIES) if self.ha else None
        if ha:
            on = lambda k: " checked" if ha.get(k) == "on" else ""  # noqa: E731
            sched = (
                f'<form data-config="ha"><label class="check"><input type="checkbox" name="enabled"{on("enabled")}><span>Bật lịch chạy hằng ngày</span></label>'
                f'<label><span>Giờ chạy</span><input type="time" name="run_time" value="{e((ha.get("run_time") or "06:08")[:5])}"></label>'
                f'<label class="check"><input type="checkbox" name="notify_on_success"{on("notify_on_success")}><span>Thông báo khi ĐẠT</span></label>'
                f'<label class="check"><input type="checkbox" name="notify_on_failure"{on("notify_on_failure")}><span>Thông báo khi lỗi hoặc KHÔNG ĐẠT</span></label><button>Lưu lịch</button></form>'
            )
        else:
            sched = '<p class="muted">Chưa đọc được các helper strategic_briefing_v7 trong Home Assistant. Kiểm tra package đã được nạp.</p>'
        yes = lambda b: "Đã đặt" if b else "Chưa đặt"  # noqa: E731
        return self.page(
            req,
            "Cấu hình",
            (
                f"{self.mode_switch()}{await self.ai_picker()}"
                f'<section><h1>Cấu hình</h1><h2>Lịch và thông báo</h2>{sched}</section><section><h2>Bản Có phí: mô hình và giới hạn</h2><form data-config="app">{"".join(fields)}<button>Lưu</button></form>'
                '<p class="muted">Áp dụng từ lần chạy kế tiếp.</p></section>'
                f'<section><h2>Bí mật</h2><dl class="facts"><div><dt>Anthropic API key</dt><dd>{yes(c["anthropic_api_key"])}</dd></div><div><dt>OpenAI API key</dt><dd>{yes(c["openai_api_key"])}</dd></div></dl>'
                '<p class="muted">Chỉ nhập ở tab Cấu hình của add-on. Trang này không bao giờ hiển thị giá trị.</p></section>'
            ),
            "config",
        )

    async def logs(self, req: web.Request) -> web.Response:
        path = self.cfg.data_dir / "logs" / "briefing.log"
        lines = (await asyncio.to_thread(path.read_text, "utf-8", "replace")).splitlines()[-300:] if path.exists() else []
        return self.page(
            req, "Log", f'<section><h1>Log</h1><p class="muted">300 dòng cuối, đã che bí mật.</p><pre class="log">{e(REDACTOR.clean(chr(10).join(lines)))}</pre></section>', ""
        )

    # --- API ---
    async def health(self, _: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "version": __version__})

    async def ready(self, _: web.Request) -> web.Response:
        checks = {"database": self.db.ping(), **self.ready_check()}
        if self.cfg.mode == "paid":
            checks |= {"spec": self.cfg.spec_path.exists(), "api_key": bool(self.cfg.api_key())}
        return web.json_response({"ready": all(checks.values()), "checks": checks}, status=200 if all(checks.values()) else 503)

    async def api_status(self, _: web.Request) -> web.Response:
        s = await asyncio.to_thread(self.state)
        s["latest_attempt"]["status_text"] = STATUS_VI.get(s["latest_attempt"]["status"], "")
        return web.json_response(s, dumps=dumps)

    async def api_source(self, req: web.Request) -> web.Response:
        run, sid = req.match_info["run"], req.match_info["sid"]
        s = next((x for x in self.db.get_data(run, "sources", []) if x["id"] == sid), None)
        if not s:
            raise web.HTTPNotFound(text="Không có nguồn này")
        claims = [x["claim"] for x in self.db.get_data(run, "evidence", {}).get("evidence", []) if x["source_id"] == sid][:12]
        return web.json_response(
            {k: s[k] for k in ("id", "title", "url", "publisher", "published_at", "source_type")} | {"accessed": to_local(s["accessed_at"]), "claims": claims}, dumps=dumps
        )

    async def api_command(self, req: web.Request) -> web.Response:
        d = await req.json()
        res = await asyncio.to_thread(
            self.jobs.submit,
            {
                "action": d.get("action"),
                "reason": "dashboard",
                "report_date": "auto",
                "force": d.get("force") is True,
                "ts": time.time(),
                "command_id": f"web-{secrets.token_hex(8)}",
            },
        )
        return web.json_response(res, status=202 if res["accepted"] else 409, dumps=dumps)

    async def api_config(self, req: web.Request) -> web.Response:
        d = await req.json()
        try:
            if d.get("scope") == "mode":
                mode = await asyncio.to_thread(self.modes.set, d["values"]["mode"])
                self.on_config()
                return web.json_response({"message": f"Đã chuyển sang {LABELS[mode]}"}, dumps=dumps)
            if d.get("scope") == "ha":
                if not self.ha:
                    raise ValueError("Không nối được Home Assistant")
                await self.ha.write(HA_ENTITIES, d["values"])
            else:
                vals = {k: validate_edit(k, v) for k, v in d["values"].items()}
                for k, v in vals.items():
                    await asyncio.to_thread(self.db.set_setting, k, v)
                    setattr(self.cfg, k, v)
        except (ValueError, KeyError, TypeError) as err:
            return web.json_response({"message": f"Không lưu được: {err}"}, status=400, dumps=dumps)
        return web.json_response({"message": "Đã lưu"}, dumps=dumps)

    async def download(self, req: web.Request) -> web.Response:
        r = await asyncio.to_thread(self.db.report, int(req.match_info["id"]))
        if not r:
            raise web.HTTPNotFound(text="Không có báo cáo này")
        return web.Response(
            text=r["markdown"], content_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="ban-tin-{r["report_date"]}-r{r["revision"]}.md"'}
        )
