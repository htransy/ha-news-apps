"""Giao diện Ingress. Chỉ nhận kết nối từ cổng Ingress của Supervisor."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from html import escape
from pathlib import Path
from typing import Any

from aiohttp import web

from ..controller import MODES, Controller, RunRejected
from ..free.report import CRITERIA as FREE_CRITERIA
from ..providers.base import ProviderError
from ..reporting.publish import export_zip
from ..reporting.render import CRITERIA_LABELS, safe_url, to_html_body
from ..research.catalog import COVERAGE_LABELS, GROUPS, SECTIONS, SOURCE_LABELS
from ..research.prompts import CRITERIA
from ..state_machine import FREE_MAX, FREE_PASS, MIN_TOTAL

LOG = logging.getLogger(__name__)
INGRESS_IP = "172.30.32.2"
STATIC = Path(__file__).parent.parent / "static"
CTL: web.AppKey[Controller] = web.AppKey("ctl", Controller)
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
STATUS_VI = {
    "idle": "Đang chờ", "precheck": "Kiểm tra đầu vào", "researching": "Đang nghiên cứu",
    "coverage_check": "Kiểm tra bao phủ", "drafting": "Đang soạn", "claim_audit": "Kiểm toán",
    "validating": "Đang kiểm định", "remediating_1": "Khắc phục vòng 1",
    "remediating_2": "Khắc phục vòng 2", "rendering": "Đang dựng báo cáo",
    "approved": "Đạt nghiệm thu", "limited": "Chưa đạt nghiệm thu", "failed": "Thất bại",
    "cancelled": "Đã hủy"}
VERIFY_VI = {"VERIFIED": "Đủ", "PARTIAL": "Một phần", "INSUFFICIENT": "Chưa đủ"}
Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@web.middleware
async def security(request: web.Request, handler: Handler) -> web.StreamResponse:
    allowed = {INGRESS_IP}
    if os.environ.get("TSB_ALLOW_LOCAL") == "1":  # chỉ dùng khi phát triển trên máy cá nhân
        allowed |= {"127.0.0.1", "::1"}
    if request.path != "/health" and request.remote not in allowed:
        raise web.HTTPForbidden(text="Chỉ truy cập qua Home Assistant Ingress")
    if request.method == "POST" and request.headers.get("X-TSB") != "1":
        raise web.HTTPForbidden(text="Thiếu tiêu đề chống giả mạo")
    try:
        resp = await handler(request)
    except web.HTTPException as err:
        err.headers["Content-Security-Policy"] = CSP
        raise
    resp.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                         "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return resp


def _base(request: web.Request) -> str:
    raw = request.headers.get("X-Ingress-Path", "")
    return raw.rstrip("/") if re.fullmatch(r"/[\w/.-]*", raw) else ""


def page(request: web.Request, active: str, title: str, body: str) -> web.Response:
    base = _base(request)
    items = (("", "Tổng quan"), ("report/latest", "Bản tin"), ("history", "Lịch sử"),
             ("evidence", "Bằng chứng"), ("diagnostics", "Chẩn đoán"))
    nav = "".join(f'<a href="{base}/{u}"{" aria-current=page" if u == active else ""}>{t}</a>'
                  for u, t in items)
    html = (f'<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><title>{escape(title)}</title>'
            f'<link rel="stylesheet" href="{base}/static/style.css">'
            f'<script src="{base}/static/app.js" defer></script></head>'
            f'<body data-base="{base}"><header class="top"><strong>Tech Science Briefing</strong>'
            f"<nav>{nav}</nav></header><main>{body}</main></body></html>")
    return web.Response(text=html, content_type="text/html")


def tbl(head: list[str], rows: list[list[Any]], empty: str = "Chưa có dữ liệu") -> str:
    """Ô là chuỗi đã escape khi bọc trong tuple ('html', ...), còn lại sẽ được escape."""
    if not rows:
        return f'<p class="muted">{escape(empty)}</p>'

    def cell(c: Any) -> str:
        return c[1] if isinstance(c, tuple) else escape("" if c is None else str(c))
    return ('<div class="scroll"><table><thead><tr>' + "".join(f"<th>{escape(h)}</th>" for h in head)
            + "</tr></thead><tbody>" + "".join(
                "<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>" for r in rows)
            + "</tbody></table></div>")


def bar(label: str, value: float | None, top: float, target: float | None = None) -> str:
    shown = "Chưa có" if value is None else f"{value:g}/{top:g}"
    ok = value is not None and (target is None or value >= target)
    return (f'<div class="bar"><span>{escape(label)}</span><meter min="0" max="{top}" '
            f'value="{value or 0}"{"" if ok else " class=low"}>{shown}</meter><b>{shown}</b></div>')


def status_vi(status: str, mode: str) -> str:
    if mode == "free" and status in ("approved", "limited"):
        return ("Đạt" if status == "approved" else "Chưa đạt") + " tiêu chí bản Miễn phí"
    return STATUS_VI[status]


def mode_switch(ctl: Controller) -> str:
    """Thanh trượt Miễn phí / Có phí. Bên đang dùng sáng lên, bên kia tắt đi."""
    mode = ctl.mode
    notes = {"free": "AI của Home Assistant, 10 tiêu chí riêng", "paid": "Khóa riêng, đủ 21 mục, chuẩn 45/50"}
    sides = "".join(
        f'<button type="button" data-mode="{k}" aria-pressed="{str(k == mode).lower()}">'
        f"<b>{MODES[k]}</b><small>{notes[k]}</small></button>" for k in MODES)
    return (f'<section class="mode" id="mode" data-mode="{mode}" role="group" '
            f'aria-label="Chế độ bản tin"><span class="thumb" aria-hidden="true"></span>{sides}</section>'
            '<p id="mode-message" class="muted" role="status"></p>')


def ai_picker(ctl: Controller) -> str:
    if ctl.mode != "free":
        return ""
    chosen = [*ctl.ai_entities(), "", ""]

    def pick(label: str, value: str) -> str:
        now = f'<option value="{escape(value)}" selected>{escape(value)}</option>' if value else ""
        return (f'<label>{label} <select data-ai><option value="">Không dùng</option>{now}</select></label>')
    return ('<section><h2>AI miễn phí để dịch và tóm tắt</h2><p class="filters" id="ai">'
            + pick("AI chính", chosen[0]) + pick("AI dự phòng", chosen[1])
            + '</p><p class="muted" id="ai-message" role="status">Lấy từ AI Task có sẵn trong Home '
            "Assistant, app không giữ khóa. AI có miễn phí hay không tùy tài khoản đã nối với Home "
            "Assistant, app không tự kiểm tra được.</p></section>")


async def index(request: web.Request) -> web.Response:
    ctl = request.app[CTL]
    s = ctl.snapshot()
    names = {"SEARCH_QUERIES": "Truy vấn", "SOURCE_FETCHES": "Lượt tải nguồn",
             "LLM_CALLS": "Lượt gọi AI"}
    problems = "".join(f'<p class="badge warn">{escape(x)}</p>' for x in ctl.problems())
    if ctl.settings.dry_run:
        problems += '<p class="badge dry">Đang ở chế độ chạy thử với dữ liệu giả lập</p>'
    groups = "".join(
        f'<div class="tile"><b>{g.id}</b><span>{escape(g.name)}</span>'
        f'<strong>{s["groups"].get(g.id, "Chưa có")}</strong></div>' for g in GROUPS.values())
    gate = {None: "Chưa kiểm định", 0: "Không đạt", 1: "Đạt"}[s["hard_gate"]]
    free = s["run_mode"] == "free"
    if free:
        marks = "".join(f'<li class="{"ok" if ok else "warn"}"><b>{"Đạt" if ok else "Chưa đạt"}</b>'
                        f"<span>{escape(name)}</span><small>{escape(detail)}</small></li>"
                        for name, detail, ok in s["checks"])
        scores = (f'<h2>10 tiêu chí bản Miễn phí</h2><ul class="checks">{marks}</ul>' if marks
                  else '<h2>10 tiêu chí bản Miễn phí</h2><p class="muted">Chưa có</p>')
    else:
        scores = "<h2>Điểm từng tiêu chí</h2>" + (
            "".join(bar(k, v, 10, 8) for k, v in s["criteria"].items())
            or '<p class="muted">Chưa có</p>')
    target = FREE_PASS if s["score_max"] == FREE_MAX else MIN_TOTAL
    body = f"""{mode_switch(ctl)}{problems}
<section class="status" id="live" data-running="{int(s['running'])}">
<h1>{escape(status_vi(s['status'], s['run_mode']))}</h1>
<dl><dt>Chế độ lần chạy này</dt><dd>{MODES[s['run_mode']]}</dd>
<dt>Giai đoạn</dt><dd id="phase">{escape(s['phase'])}</dd>
<dt>Bắt đầu</dt><dd class="time">{escape(s['started_at'] or 'Chưa chạy')}</dd>
<dt>Lần chạy tiếp theo</dt><dd class="time">{escape(s['next_run'] or 'Chưa đặt lịch')}</dd>
<dt>Cổng cứng</dt><dd>{gate}</dd>
<dt>Nguồn đã mở</dt><dd>{s['sources']}</dd>
<dt>{'Tin đã chọn' if free else 'Bằng chứng'}</dt><dd>{s['evidence']}</dd>
<dt>Lỗi gần nhất</dt><dd>{escape(s['last_error'] or 'Không có')}</dd></dl>
<p class="actions"><button data-cmd="run"{' disabled' if s['running'] else ''}>Chạy ngay</button>
<button data-cmd="retry"{' disabled' if s['running'] else ''}>Chạy lại</button>
<button data-cmd="cancel"{'' if s['running'] else ' disabled'}>Hủy an toàn</button></p>
<p id="message" role="status"></p></section>
{ai_picker(ctl)}
<h2>{'Số tin theo nhóm' if free else 'Độ bao phủ theo nhóm'}</h2><div class="tiles">{groups}</div>
{scores}
{bar('Tổng', s['score'], s['score_max'], target)}
<h2>Tài nguyên đã dùng</h2>
{''.join(bar(names[k], v[0], v[1]) for k, v in s['usage'].items()) or '<p class="muted">Chưa có</p>'}"""
    return page(request, "", "Tổng quan", body)


def _report_row(ctl: Controller, key: str) -> Any:
    sql = ("SELECT p.*, r.dry_run, r.score_total FROM reports p JOIN runs r ON r.id=p.run_id "
           "WHERE r.finished_at IS NOT NULL AND r.phase LIKE 'PUBLISH%'")
    if key == "latest":  # ưu tiên báo cáo thật hơn báo cáo chạy thử
        return ctl.db.one(sql + " ORDER BY r.dry_run, p.id DESC LIMIT 1")
    return ctl.db.one(sql + " AND p.run_id=?", int(key))


async def report(request: web.Request) -> web.Response:
    ctl = request.app[CTL]
    row = _report_row(ctl, request.match_info["key"])
    if row is None:
        return page(request, "report/latest", "Bản tin",
                    "<h1>Chưa có bản tin</h1><p>Bấm Chạy ngay ở trang Tổng quan để tạo.</p>")
    path = ctl.settings.reports_dir / row["json_path"]
    model = json.loads(path.read_text(encoding="utf-8"))
    base = _base(request)
    tools = (f'<p class="actions"><a class="button" href="{base}/export/{row["run_id"]}">'
             "Tải gói báo cáo và bằng chứng (ZIP)</a></p>")
    return page(request, "report/latest", model["title"],
                f'<div class="layout">{to_html_body(model)}</div>{tools}')


def _free_rows(ctl: Controller, runs: list[int]) -> list[list[Any]]:
    got = {(r["run_id"], r["rule_id"]): r for r in ctl.db.all(
        "SELECT run_id, rule_id, passed, message FROM validation_results WHERE validator_type='FREE'")}
    return [[name, *("" if (r := got.get((i, f"F{k:02}"))) is None else "Đạt" if r["passed"]
                     else "Chưa đạt" for i in runs)] for k, (name, _) in enumerate(FREE_CRITERIA, 1)]


async def history(request: web.Request) -> web.Response:
    ctl, base = request.app[CTL], _base(request)
    status = request.query.get("status", "")
    rows = ctl.db.all(
        "SELECT r.*, p.id pid FROM runs r LEFT JOIN reports p ON p.run_id=r.id "
        "WHERE r.finished_at IS NOT NULL AND (?='' OR r.status=?) ORDER BY r.id DESC LIMIT 200",
        status, status)
    options = "".join(f'<option value="{k}"{" selected" if k == status else ""}>{v}</option>'
                      for k, v in (("", "Tất cả"), *((x, STATUS_VI[x]) for x in (
                          "approved", "limited", "failed", "cancelled"))))
    link = '<a href="{}/report/{}">Xem</a>'
    table = tbl(["Ngày", "Chế độ", "Trạng thái", "Điểm", "Loại", "Lý do", "Báo cáo"], [
        [r["report_date"], MODES[r["mode"]], status_vi(r["status"], r["mode"]),
         "" if r["score_total"] is None else
         f"{r['score_total']:g}/{FREE_MAX if r['mode'] == 'free' else 50}",
         "Chạy thử" if r["dry_run"] else "Thật", r["failure_reason"],
         ("html", link.format(base, r["id"])) if r["pid"] and r["status"] in (
             "approved", "limited") else ""] for r in rows])
    # Hai chế độ dùng hai thang điểm nên chỉ so các kỳ cùng chế độ đang chọn.
    last = ctl.db.all("SELECT * FROM runs WHERE status IN ('approved','limited') AND dry_run=? AND "
                      "mode=? ORDER BY id DESC LIMIT 15", int(ctl.settings.dry_run), ctl.mode)[::-1]
    compare = tbl(["Tiêu chí", *(f"{r['report_date'][8:]}/{r['report_date'][5:7]}" for r in last)],
                  (_free_rows(ctl, [r["id"] for r in last]) if ctl.mode == "free" else
                   [[CRITERIA_LABELS[c], *(r[f"score_{c}"] for r in last)] for c in CRITERIA])
                  + [["Tổng", *(r["score_total"] for r in last)]] if last else [])
    return page(request, "history", "Lịch sử",
                f'<h1>Lịch sử</h1><form method="get"><label>Trạng thái <select name="status" '
                f'data-submit>{options}</select></label></form>{table}'
                f"<h2>So sánh tối đa 15 kỳ gần nhất, bản {MODES[ctl.mode]}</h2>{compare}")


async def evidence(request: web.Request) -> web.Response:
    ctl, q = request.app[CTL], request.query
    latest = ctl.db.value("SELECT MAX(run_id) FROM evidence")
    run = int(q["run"]) if q.get("run", "").isdigit() else latest
    group = q.get("group", "") if q.get("group") in GROUPS else ""
    section = int(q["section"]) if q.get("section", "").isdigit() else 0
    verify = q.get("verify", "") if q.get("verify") in VERIFY_VI else ""
    text = q.get("q", "")[:100]
    pattern = "%" + re.sub(r"([\\%_])", r"\\\1", text) + "%"
    rows = ctl.db.all(
        "SELECT e.*, s.url, s.title, s.publisher, s.source_type, s.published_at FROM evidence e "
        "JOIN sources s ON s.id=e.source_id WHERE e.run_id=? AND (?='' OR e.group_id=?) AND "
        "(?=0 OR e.section_id=?) AND (?='' OR e.verification_status=?) AND "
        "(e.claim LIKE ? ESCAPE '\\' OR e.entity_name LIKE ? ESCAPE '\\' OR "
        "s.title LIKE ? ESCAPE '\\' OR s.publisher LIKE ? ESCAPE '\\') "
        "ORDER BY e.section_id, e.id LIMIT 300",
        run, group, group, section, section, verify, verify, *([pattern] * 4))

    def select(name: str, label: str, items: list[tuple[Any, str]], current: Any) -> str:
        opts = "".join(f'<option value="{k}"{" selected" if str(k) == str(current) else ""}>'
                       f"{escape(v)}</option>" for k, v in items)
        return f'<label>{label} <select name="{name}" data-submit>{opts}</select></label>'

    form = ('<form method="get" class="filters">'
            + select("group", "Nhóm", [("", "Tất cả"), *((g, g) for g in GROUPS)], group)
            + select("section", "Mục", [("", "Tất cả"), *((n, f"{n}. {SECTIONS[n]}")
                                                        for n in range(4, 19))], section or "")
            + select("verify", "Xác minh", [("", "Tất cả"), *VERIFY_VI.items()], verify)
            + f'<label>Tìm <input name="q" value="{escape(text)}"></label>'
            f'<input type="hidden" name="run" value="{run or ""}"><button>Lọc</button></form>')

    def quant(raw: str) -> str:
        return "; ".join(f"{x['label']}: {x['value']} {x['unit']}" for x in json.loads(raw))

    table = tbl(["Mã", "Mục", "Tuyên bố", "Số liệu", "Phương pháp", "Giới hạn", "Nguồn",
                 "Ngày gốc", "Loại nguồn", "Xác minh"], [
        [f"E{r['id']}", r["section_id"], r["claim"], quant(r["quantitative_result_json"]),
         r["method_summary"], r["limitations"],
         ("html", f'<a href="{escape(safe_url(r["url"]))}" target="_blank" '
                  f'rel="noopener noreferrer nofollow">{escape(r["publisher"] or r["title"])}</a>'),
         (r["published_at"] or "")[:10], SOURCE_LABELS[r["source_type"]],
         VERIFY_VI[r["verification_status"]]] for r in rows], "Không có bằng chứng khớp bộ lọc")
    return page(request, "evidence", "Bằng chứng",
                f"<h1>Bằng chứng</h1><p>Lần chạy số {run or 'chưa có'}, {len(rows)} dòng.</p>"
                f"{form}{table}")


async def diagnostics(request: web.Request) -> web.Response:
    ctl = request.app[CTL]
    db, s = ctl.db, ctl.settings
    run = db.value("SELECT MAX(id) FROM runs")
    health = db.all(
        "SELECT provider, SUM(status='OK') ok, SUM(status='ERROR') bad, MAX(error_code) err, "
        "MAX(finished_at) t FROM queries WHERE run_id=? GROUP BY provider ORDER BY bad DESC, "
        "provider", run)
    cover = db.all("SELECT * FROM coverage WHERE run_id=? ORDER BY group_id, section_id", run)
    gates = db.all("SELECT * FROM validation_results WHERE run_id=? AND passed=0 "
                   "ORDER BY round_no DESC, id LIMIT 60", run)
    log = db.all("SELECT * FROM audit_log ORDER BY id DESC LIMIT 150")
    config = [["Chế độ", MODES[ctl.mode]],
              ["AI miễn phí", ", ".join(ctl.ai_entities()) or "Chưa chọn"],
              ["Tìm kiếm", s.search_provider], ["Mô hình soạn", f"{s.llm_provider} {s.llm_model}"],
              ["Phản biện", f"{s.critic_provider} {s.critic_model}"],
              ["Khóa tìm kiếm", "Đã nhập" if s.search_api_key else "Chưa nhập"],
              ["Khóa mô hình AI", "Đã nhập" if s.llm_api_key else "Chưa nhập"],
              ["Phiên bản add-on", ctl.snapshot()["version"]],
              ["Phiên bản lược đồ CSDL", db.schema_version]]
    return page(request, "diagnostics", "Chẩn đoán", "<h1>Chẩn đoán</h1>"
                + tbl(["Cấu hình", "Giá trị"], config)
                + "<h2>Sức khỏe nguồn trong lần chạy gần nhất</h2>"
                + tbl(["Nguồn", "Thành công", "Lỗi", "Mã lỗi", "Lần cuối"],
                      [[r["provider"], r["ok"], r["bad"], r["err"], r["t"]] for r in health])
                + "<h2>Ma trận bao phủ</h2>"
                + tbl(["Nhóm", "Mục", "Trạng thái", "Căn cứ"],
                      [[r["group_id"], r["section_id"], COVERAGE_LABELS[r["status"]], r["reason"]]
                       for r in cover])
                + "<h2>Cổng không đạt</h2>"
                + tbl(["Vòng", "Cổng", "Mức", "Mục", "Nội dung"],
                      [[r["round_no"], r["rule_id"], r["severity"], r["section_id"], r["message"]]
                       for r in gates], "Không có")
                + "<h2>Nhật ký máy trạng thái</h2>"
                + tbl(["Thời điểm (UTC)", "Lần chạy", "Giai đoạn", "Sự kiện", "Nội dung"],
                      [[r["timestamp"], r["run_id"], r["phase"], r["event_type"], r["message"]]
                       for r in log]))


async def api_status(request: web.Request) -> web.Response:
    return web.json_response(request.app[CTL].snapshot())


async def api_command(request: web.Request) -> web.Response:
    ctl, cmd = request.app[CTL], request.match_info["cmd"]
    try:
        if cmd == "cancel":
            ok = ctl.cancel()
            text = "Sẽ dừng ở điểm an toàn kế tiếp" if ok else "Không có lần chạy nào"
        else:
            text = f"Đã bắt đầu lần chạy {ctl.start('manual' if cmd == 'run' else 'retry')}"
    except RunRejected as err:
        return web.json_response({"message": str(err)}, status=409)
    return web.json_response({"message": text})


async def api_mode(request: web.Request) -> web.Response:
    ctl, mode = request.app[CTL], request.match_info["mode"]
    try:
        ctl.set_mode(mode)
    except RunRejected as err:
        return web.json_response({"message": str(err), "mode": ctl.mode}, status=409)
    extra = " Lần đang chạy vẫn giữ chế độ cũ." if ctl.active_run else ""
    return web.json_response({"message": f"Đang dùng bản {MODES[mode]}.{extra}", "mode": mode})


async def api_ai_list(request: web.Request) -> web.Response:
    ctl = request.app[CTL]
    try:
        found = await ctl.ai.entities() if ctl.ai else []
    except ProviderError as err:
        LOG.warning("Không đọc được danh sách AI Task: %s", err.code)
        return web.json_response({"message": "Không đọc được danh sách AI từ Home Assistant"}, status=502)
    return web.json_response({"entities": found, "chosen": ctl.ai_entities()})


async def api_ai_set(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        request.app[CTL].set_ai([str(x) for x in body["entities"]])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"message": "Lựa chọn AI không hợp lệ"}, status=400)
    return web.json_response({"message": "Đã lưu lựa chọn AI"})


async def export(request: web.Request) -> web.StreamResponse:
    ctl = request.app[CTL]
    rid = int(request.match_info["run"])
    target = ctl.settings.cache_dir / f"tsb_run{rid}.zip"
    if export_zip(ctl.db, ctl.settings.reports_dir, rid, target) is None:
        raise web.HTTPNotFound(text="Không có báo cáo này")
    data = target.read_bytes()
    target.unlink()
    return web.Response(body=data, content_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="tsb_run{rid}.zip"'})


async def health(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


def create_app(controller: Controller) -> web.Application:
    app = web.Application(middlewares=[security], client_max_size=64 * 1024)
    app[CTL] = controller
    app.add_routes([
        web.get("/", index), web.get(r"/report/{key:latest|\d+}", report),
        web.get("/history", history), web.get("/evidence", evidence),
        web.get("/diagnostics", diagnostics), web.get("/api/status", api_status),
        web.post(r"/api/{cmd:run|retry|cancel}", api_command),
        web.post(r"/api/mode/{mode:free|paid}", api_mode),
        web.get("/api/ai", api_ai_list), web.post("/api/ai", api_ai_set),
        web.get(r"/export/{run:\d+}", export), web.get("/health", health),
        web.static("/static", STATIC)])
    return app
