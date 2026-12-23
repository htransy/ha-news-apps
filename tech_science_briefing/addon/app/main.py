"""Điểm khởi động của add-on."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal

from aiohttp import web

from .config import load_settings, setup_logging
from .controller import MODES, Controller
from .database import Database
from .mqtt.bridge import MqttBridge, supervisor_mqtt
from .providers.ha_ai import HomeAssistantAI
from .version import SOFTWARE_VERSION
from .web.server import create_app

LOG = logging.getLogger("tsb")
PORT = 8099


async def serve() -> None:
    settings = load_settings()
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    setup_logging(settings, [token] if token else [])
    LOG.info("Tech Science Briefing %s khởi động", SOFTWARE_VERSION)
    db = Database(settings.db_path)
    ctl = Controller(settings, db, ai=HomeAssistantAI(token) if token else None)
    LOG.info("Chế độ: %s", MODES[ctl.mode])
    for problem in ctl.problems():
        LOG.warning("Cấu hình: %s", problem)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows, chỉ khi phát triển
            loop.add_signal_handler(sig, stop.set)

    host = "127.0.0.1" if os.environ.get("TSB_ALLOW_LOCAL") == "1" else "0.0.0.0"  # noqa: S104  # nosec B104
    runner = web.AppRunner(create_app(ctl), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host, PORT).start()

    bridge: MqttBridge | None = None

    async def connect_mqtt() -> None:
        """Broker có thể khởi động sau add-on, nên hỏi Supervisor lặp lại tới khi có."""
        nonlocal bridge
        delay = 5
        while True:
            if cfg := await supervisor_mqtt():
                setup_logging(settings, [x for x in (token, cfg.password) if x])
                bridge = MqttBridge(ctl, cfg)
                bridge.start()
                return
            if not token:
                LOG.warning("Không chạy trong Supervisor nên tắt MQTT")
                return
            await asyncio.sleep(delay)
            delay = min(300, delay * 2)

    mqtt_task = asyncio.create_task(connect_mqtt())
    ctl.recover()
    await stop.wait()
    LOG.info("Đang dừng")
    mqtt_task.cancel()
    await ctl.shutdown()
    if bridge:
        bridge.stop()
    await runner.cleanup()
    db.close()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
