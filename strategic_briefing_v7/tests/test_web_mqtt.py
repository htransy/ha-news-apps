import asyncio
import json
import re
from types import SimpleNamespace

import yaml
from aiohttp.test_utils import TestClient, TestServer
from conftest import ROOT as ADDON

from app.mqtt_bridge import DISCOVERY, ROOT, MqttBridge, discovery
from app.storage import STATUSES
from app.web.server import Dashboard


def call(dash, fn):
    async def go():
        async with TestClient(TestServer(dash.app())) as c:
            return await fn(c)

    return asyncio.run(go())


def test_pages_and_csrf(env, cfg, db):
    jobs, _, run, _ = env
    r = run()
    d = Dashboard(cfg, db, jobs, allow_peers={"127.0.0.1"})

    async def go(c):
        rep = db.latest_success()
        out = {}
        for p in (
            "/",
            "/report",
            f"/report/{rep['id']}",
            "/history?q=mô+phỏng",
            "/evidence",
            f"/evidence/{r['run_id']}",
            "/config",
            "/log",
            "/static/app.js",
            "/health",
            "/api/status",
            f"/api/source/{r['run_id']}/S001",
            f"/download/{rep['id']}",
        ):
            resp = await c.get(p, headers={"X-Ingress-Path": "/api/hassio_ingress/abc"})
            assert resp.status == 200, p
            out[p] = await resp.text()
        assert '<base href="/api/hassio_ingress/abc/">' in out["/"] and "script-src 'self'" in (await c.get("/")).headers["Content-Security-Policy"]
        assert 'class="cite" data-source="S001"' in out["/report"] and out["/report"].count('class="l1"') >= 12
        for code in ("H-20261110-01", "H-20261124-02"):
            assert code in out["/evidence"]
        bad = await c.get("/", headers={"X-Ingress-Path": '/"><script>'})
        assert "<script>" not in await bad.text()
        assert (await c.post("/api/command", json={"action": "run"})).status == 403
        ok = await c.post("/api/command", json={"action": "run"}, headers={"X-CSRF": d.csrf})
        assert ok.status == 409 and (await ok.json())["code"] == "already_passed"
        assert (await c.post("/api/config", json={"scope": "app", "values": {"anthropic_api_key": "x"}}, headers={"X-CSRF": d.csrf})).status == 400
        assert (await c.post("/api/config", json={"scope": "app", "values": {"max_repair_rounds": 2}}, headers={"X-CSRF": d.csrf})).status == 200
        assert cfg.max_repair_rounds == 2 and db.settings() == {"max_repair_rounds": 2}
        assert (await c.get("/report/999")).status == 404 and (await c.get("/static/../server.py")).status == 404
        assert (await c.get("/ready")).status == 200

    call(d, go)


def test_non_ingress_peer_forbidden(cfg, db, env):
    async def go(c):
        assert (await c.get("/")).status == 403 and (await c.get("/health")).status == 200

    call(Dashboard(cfg, db, env[0]), go)


def test_empty_state_pages(cfg, db, env):
    async def go(c):
        for p in ("/", "/report", "/history", "/evidence", "/config", "/log"):
            assert (await c.get(p)).status == 200, p

    call(Dashboard(cfg, db, env[0], allow_peers={"127.0.0.1"}), go)


class FakeMqtt:
    def __init__(self):
        self.out, self.subs = [], []

    def will_set(self, *a, **k):
        self.will = (a, k)

    def subscribe(self, t, qos):
        self.subs.append(t)

    def publish(self, topic, payload, qos=0, retain=False):
        self.out.append((topic, payload, retain))


def test_mqtt_flow(env, db):
    jobs, _, run, _ = env
    cl = FakeMqtt()
    b = MqttBridge(db, jobs.submit, cl)
    b._on_connect(cl, None, None, SimpleNamespace(is_failure=False))
    assert cl.subs == [f"{ROOT}/command", f"{ROOT}/mode/set"] and cl.out[0][0] == DISCOVERY
    jobs.on_finish = b.finished
    run()
    b.publish_state()
    last = {t: json.loads(p) for t, p, _ in cl.out if t.startswith(ROOT) and p.startswith("{")}
    assert last[f"{ROOT}/status"]["status"] == "passed" and last[f"{ROOT}/latest"]["score"] == 28
    assert [r for t, _, r in cl.out if t == f"{ROOT}/event"] == [False]
    n = len(db.runs())
    msg = lambda p, retain=False: SimpleNamespace(topic=f"{ROOT}/command", payload=p, retain=retain)  # noqa: E731
    for p in (b"\xff", b"[]", b"{", b"x" * 5000):
        b._on_message(cl, None, msg(p))
    b._on_message(cl, None, msg(json.dumps({"action": "retry", "command_id": "ret-1"}).encode(), True))
    assert len(db.runs()) == n
    b._on_message(cl, None, msg(json.dumps({"action": "run", "command_id": "again-1"}).encode()))
    assert json.loads(cl.out[-1][1])["code"] == "already_passed"


def test_discovery_entities_match_requirements():
    c = discovery()["cmps"]
    want = (
        {f"sensor.strategic_briefing_v7_{k}" for k in ("status", "progress", "latest_report_date", "latest_success_date", "quality_score", "last_duration", "last_error")}
        | {f"binary_sensor.strategic_briefing_v7_{k}" for k in ("passed", "running")}
        | {"select.strategic_briefing_v7_mode"}
    )
    assert {x["default_entity_id"] for x in c.values()} == want
    assert len({x["unique_id"] for x in c.values()}) == 10 and len(STATUSES) == 13


class Loader(yaml.SafeLoader):
    """Báo lỗi khóa trùng, điều PyYAML mặc định bỏ qua."""


def no_dup(loader, node, deep=False):
    keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
    assert len(keys) == len(set(keys)), f"khóa trùng: {keys}"
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, no_dup)


def test_package_yaml():
    text = (ADDON.parent / "home-assistant" / "packages" / "strategic_briefing_v7.yaml").read_text("utf-8")
    p = yaml.load(text, Loader)  # noqa: S506
    assert set(p) == {"input_boolean", "input_datetime", "input_button", "automation"}
    assert len({a["id"] for a in p["automation"]}) == len(p["automation"]) == 5
    defined = {f"{d}.{k}" for d in ("input_boolean", "input_datetime", "input_button") for k in p[d]}
    made = {x["default_entity_id"] for x in discovery()["cmps"].values()}
    used = set(re.findall(r"\b(?:input_\w+|binary_sensor|sensor)\.strategic_briefing_v7_\w+", text))
    assert used <= defined | made and all(k.startswith("strategic_briefing_v7") for d in ("input_boolean", "input_datetime", "input_button") for k in p[d])
    assert not re.search(r"password|api_key|sk-", text, re.I)
    for a in p["automation"]:
        for s in a["actions"]:
            assert not {"wait_template", "wait_for_trigger", "delay"} & set(s)  # không chờ add-on


def test_addon_config_schema_matches():
    from dataclasses import fields

    from app.config import Config

    c = yaml.load((ADDON / "config.yaml").read_text("utf-8"), Loader)  # noqa: S506
    known = {f.name for f in fields(Config)}
    assert set(c["schema"]) <= known and set(c["options"]) <= set(c["schema"])
    d = Config()
    for k, v in c["options"].items():
        assert v == getattr(d, k), k
    assert "privileged" not in c and "ports" not in c and "host_network" not in c and c["ingress"] is True
    assert not c["options"]["anthropic_api_key"] and not c["options"]["openai_api_key"]


def test_run_script_keeps_supervisor_env_and_version_in_sync():
    from app import __version__

    raw = (ADDON / "run.sh").read_bytes()
    assert raw.startswith(b"#!/usr/bin/with-contenv sh\n") and b"\r" not in raw
    assert yaml.safe_load((ADDON / "config.yaml").read_text("utf-8"))["version"] == __version__
