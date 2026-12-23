"""Chạy thử đầu cuối: broker MQTT thật, HTTP thật, provider giả lập (dry_run)."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest
from aiohttp import ClientSession, web
from app.config import Settings
from app.controller import Controller
from app.database import Database
from app.mqtt import discovery as d
from app.mqtt.bridge import MqttBridge, MqttConfig
from app.providers.mock import MockFreeAI
from app.web.server import create_app
from helpers import phases

amqtt = pytest.importorskip("amqtt.broker")
ROOT = Path(__file__).parents[2]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def start_broker(port):
    b = amqtt.Broker({"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
                      "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {
                          "allow_anonymous": True}}})
    await b.start()
    return b


async def until(check, seconds=30):
    for _ in range(int(seconds * 20)):
        if check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("Hết thời gian chờ")


class Watcher:
    """Đóng vai Home Assistant: nhận mọi thông điệp và gửi lệnh."""

    def __init__(self, port):
        self.seen, self.log = {}, []
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.c.on_connect = lambda c, *_: c.subscribe("#", 1)
        self.c.on_message = self._msg
        self.c.reconnect_delay_set(1, 1)
        self.c.connect_async("127.0.0.1", port)
        self.c.loop_start()

    def _msg(self, _c, _u, m):
        self.seen[m.topic] = m.payload.decode()
        self.log.append((m.topic, m.payload.decode()))

    def state(self):
        return json.loads(self.seen.get(d.STATE, "{}"))


def test_dry_run_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("TSB_ALLOW_LOCAL", "1")

    async def go():
        port = free_port()
        broker = await start_broker(port)
        s = Settings(data_dir=tmp_path, dry_run=True)
        ctl = Controller(s, Database(s.db_path), ai=MockFreeAI())
        ctl.set_mode("paid")
        bridge = MqttBridge(ctl, MqttConfig("127.0.0.1", port))
        runner = web.AppRunner(create_app(ctl))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        base = f"http://127.0.0.1:{runner.addresses[0][1]}"
        ha = Watcher(port)
        bridge.start()
        try:
            await until(lambda: ha.seen.get(d.AVAILABILITY) == "online" and d.STATE in ha.seen)
            for topic in d.discovery_messages():
                assert json.loads(ha.seen[topic])["unique_id"]
            ha.c.publish(d.SCHEDULE_SET, "06:15:00", 1, retain=True)
            await until(lambda: ha.state().get("next_run"))
            ha.c.publish(d.CMD["run"], "SCHEDULED", 1)
            await until(lambda: ha.state().get("status") == "approved", 60)
            state = ha.state()
            assert state["dry_run"] is True
            assert state["approved"] is False  # chạy thử không bao giờ là bản đạt thật
            assert state["coverage"] == 100
            seen = [json.loads(p)["status"] for t, p in ha.log if t == d.STATE]
            assert {"researching", "drafting", "validating", "rendering"} <= set(seen)
            assert phases(ctl.db, 1)[-1] == "PUBLISH_APPROVED"

            async with ClientSession() as http:
                async def get(path, **kw):
                    async with http.get(base + path, **kw) as r:
                        return r.status, await r.read(), r.headers
                for path in ("/", "/history", "/history?status=approved", "/evidence?group=R07&q=%25",
                             "/diagnostics", "/report/1", "/health", "/static/app.js"):
                    assert (await get(path))[0] == 200, path
                status, body, head = await get("/report/latest", headers={
                    "X-Ingress-Path": "/api/hassio_ingress/abc"})
                html = body.decode()
                assert status == 200
                assert html.count("<section id=") == 21
                assert "CHẠY THỬ" in html
                assert 'src="/api/hassio_ingress/abc/static/app.js"' in html
                assert "script-src 'self'" in head["Content-Security-Policy"]
                assert (await get("/report/99"))[0] == 200
                assert (await get("/export/99"))[0] == 404
                assert (await get("/export/1"))[1][:2] == b"PK"
                assert (await get("/static/../config.py"))[0] == 404
                async with http.post(base + "/api/run") as r:
                    assert r.status == 403  # thiếu tiêu đề chống giả mạo
                async with http.post(base + "/api/cancel", headers={"X-TSB": "1"}) as r:
                    assert r.status == 200

            # Thanh trượt trong Home Assistant, rồi chạy bản Miễn phí qua cùng đường lệnh.
            ha.c.publish(d.MODE_SET, "Miễn phí", 1)
            await until(lambda: ha.state().get("mode") == "free")
            ha.c.publish(d.CMD["run"], "PRESS", 1)
            await until(lambda: ha.state().get("run_mode") == "free"
                        and ha.state().get("status") == "approved", 60)
            assert (ha.state()["score"], ha.state()["score_max"]) == (10, 10)
            async with ClientSession() as http:
                for path in ("/", "/history", "/evidence", "/diagnostics", "/report/2", "/export/2"):
                    async with http.get(base + path) as r:
                        assert r.status == 200, path
                async with http.get(base + "/") as r:
                    page = await r.text()
                assert 'id="mode" data-mode="free"' in page
                assert page.count("<li class=\"ok\">") == 10
                async with http.get(base + "/api/ai") as r:
                    assert len((await r.json())["entities"]) == 2
                async with http.post(base + "/api/mode/paid") as r:
                    assert r.status == 403
                for body, want in (({"entities": ["ai_task.gia_lap", ""]}, 200),
                                   ({"entities": ["light.den"]}, 400), ({}, 400)):
                    async with http.post(base + "/api/ai", json=body, headers={"X-TSB": "1"}) as r:
                        assert r.status == want
                assert ctl.ai_entities() == ["ai_task.gia_lap"]
                async with http.post(base + "/api/mode/paid", headers={"X-TSB": "1"}) as r:
                    assert (await r.json())["mode"] == "paid"

            # MQTT mất rồi có lại: trạng thái mới nhất phải được gửi lại.
            await broker.shutdown()
            await until(lambda: not bridge.connected)
            ctl.set_enabled(False)
            ha.seen.clear()
            broker = await start_broker(port)
            await until(lambda: ha.seen.get(d.ENABLED_STATE) == "OFF"
                        and ha.seen.get(d.AVAILABILITY) == "online", 60)
            ha.c.publish("homeassistant/status", "online", 1)  # HA khởi động lại: gửi lại discovery
        finally:
            await asyncio.to_thread(bridge.stop)
            await asyncio.to_thread(ha.c.disconnect)
            ha.c.loop_stop()
            await runner.cleanup()
            await broker.shutdown()
            ctl.db.close()
    asyncio.run(go())


def test_ingress_only(tmp_path, monkeypatch):
    monkeypatch.delenv("TSB_ALLOW_LOCAL", raising=False)

    async def go():
        s = Settings(data_dir=tmp_path, dry_run=True)
        ctl = Controller(s, Database(s.db_path))
        runner = web.AppRunner(create_app(ctl))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        base = f"http://127.0.0.1:{runner.addresses[0][1]}"
        async with ClientSession() as http:
            for path, want in (("/", 403), ("/api/status", 403), ("/health", 200)):
                async with http.get(base + path, headers={"X-Forwarded-For": "172.30.32.2"}) as r:
                    assert r.status == want
        await runner.cleanup()
    asyncio.run(go())


def test_process_starts_without_supervisor(tmp_path):
    """Khởi động đúng lệnh mà container dùng: python -m app.main."""
    (tmp_path / "options.json").write_text('{"dry_run": true}', encoding="utf-8")
    env = {**os.environ, "TSB_DATA_DIR": str(tmp_path), "TSB_ALLOW_LOCAL": "1"}
    env.pop("SUPERVISOR_TOKEN", None)
    proc = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=ROOT / "addon", env=env,
                            stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8099/health", timeout=1) as r:
                    assert r.read() == b"ok"
                break
            except OSError:
                assert proc.poll() is None, proc.stderr.read().decode("utf-8", "replace")
                __import__("time").sleep(0.2)
        else:
            raise AssertionError("Không khởi động được")
    finally:
        proc.terminate()
        proc.wait(10)
    assert (tmp_path / "db" / "tsb.sqlite").exists()
