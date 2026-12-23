"""Khởi động add-on: cấu hình, CSDL, hàng đợi, MQTT, dashboard."""

from __future__ import annotations

import asyncio
import logging
import os
import signal

from aiohttp import web

from . import __version__, config, spec
from .free.briefing import FreeBriefing
from .ha_api import HomeAssistant
from .job_manager import JobManager
from .modes import LABELS, ModeRunner, ModeSwitch
from .mqtt_bridge import MqttBridge
from .orchestrator import Orchestrator
from .storage import Storage
from .util import REDACTOR, setup_logging
from .web.server import Dashboard

log = logging.getLogger("main")
PORT = 8099


async def main() -> None:
    cfg = config.load()
    setup_logging(cfg.data_dir / "logs", cfg.log_level)
    storage = Storage(cfg.data_dir)
    config.apply_edits(cfg, storage.settings())
    log.info("Strategic Briefing %s, chế độ %s, provider %s, model %s", __version__, LABELS[cfg.mode], cfg.provider, cfg.effective_model())
    try:
        spec.ensure_seeded(cfg.spec_path, cfg.seed_spec_path)
        log.info("Đặc tả SHA-256 %s", spec.load(cfg.spec_path).sha256)
    except (spec.SpecError, OSError) as e:
        log.error("Đặc tả chưa dùng được: %s", e)

    ha = HomeAssistant()
    REDACTOR.add(ha.token)
    modes = ModeSwitch(cfg, storage)
    runner_ = ModeRunner(cfg, storage, FreeBriefing(cfg, storage, ha.ask_ai if ha.token else None), Orchestrator(cfg, storage))
    jobs = JobManager(cfg, storage, runner_)
    bridge = MqttBridge(storage, jobs.submit, modes=modes)
    jobs.on_change, jobs.on_finish = bridge.publish_state, bridge.finished

    dev_peers = {"127.0.0.1"} if os.environ.get("SBV7_DEV") == "1" else None
    dash = Dashboard(cfg, storage, jobs, ha if ha.token else None, lambda: {"mqtt": bridge.connected.is_set()}, dev_peers, modes, bridge.publish_state)
    runner = web.AppRunner(dash.app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1" if dev_peers else "0.0.0.0", PORT).start()  # noqa: S104  chỉ trong mạng add-on, middleware lọc theo IP

    broker = {"host": cfg.mqtt_host, "port": cfg.mqtt_port, "username": cfg.mqtt_username, "password": cfg.mqtt_password}
    if not cfg.mqtt_host and ha.token:
        broker = await ha.mqtt() or broker
    if broker["host"]:
        REDACTOR.add(broker.get("password") or "")
        bridge.start(broker["host"], int(broker["port"]), broker.get("username") or "", broker.get("password") or "")
    else:
        log.error("Không có MQTT broker; dashboard vẫn chạy, lịch từ Home Assistant sẽ không tới được")
    jobs.start()

    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows khi phát triển
            signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), 1)
        except TimeoutError:
            continue
    log.info("Đang dừng")
    await asyncio.to_thread(jobs.stop)
    if broker["host"]:
        await asyncio.to_thread(bridge.stop)
    await runner.cleanup()
    storage.close()
    os._exit(0)  # luồng đang chờ mạng không được giữ tiến trình; CSDL đã ghi trạng thái aborted


if __name__ == "__main__":
    asyncio.run(main())
