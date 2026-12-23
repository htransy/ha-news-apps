"""Công tắc Miễn phí / Có phí. Chế độ được ghim theo từng lần chạy: đổi giữa chừng không ảnh hưởng bản đang chạy."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from .config import MODES, Config
from .storage import Storage

log = logging.getLogger("mode")
LABELS = {"free": "Miễn phí", "paid": "Có phí"}
PAID = ("anthropic", "openai")


class ModeSwitch:
    def __init__(self, cfg: Config, storage: Storage) -> None:
        self.cfg, self.db = cfg, storage
        self._lock = threading.Lock()

    def paid_provider(self) -> str | None:
        """Nhà cung cấp trả phí dùng được: ưu tiên lựa chọn hiện tại, rồi tới bên đã có key."""
        return next((p for p in (self.cfg.provider, *PAID) if p in PAID and self.cfg.api_key(p)), None)

    def set(self, mode: str) -> str:
        """Đổi chế độ và mọi thiết lập đi kèm. Không đủ điều kiện thì báo lỗi, giữ nguyên chế độ cũ."""
        if mode not in MODES:
            raise ValueError("Chế độ không hợp lệ")
        with self._lock:
            if mode == "paid":
                provider = self.paid_provider()
                if not provider:
                    raise ValueError("Chưa có API key trả phí, vẫn giữ chế độ Miễn phí" if self.cfg.mode == "free" else "Chưa có API key trả phí")
                if provider != self.cfg.provider:
                    # Model đang đặt là của bên kia: xóa để dùng model mặc định của bên mới.
                    for k, v in (("provider", provider), ("model", "")):
                        self.db.set_setting(k, v)
                        setattr(self.cfg, k, v)
            self.db.set_setting("mode", mode)
            self.cfg.mode = mode
        log.info("Chế độ: %s", LABELS[mode])
        return mode


class ModeRunner:
    """Chọn luồng theo chế độ đã ghim lúc lần chạy bắt đầu, kể cả khi thử lại sau lỗi mạng."""

    def __init__(self, cfg: Config, storage: Storage, free: Callable[..., dict[str, Any]], paid: Callable[..., dict[str, Any]]) -> None:
        self.cfg, self.db, self.free, self.paid = cfg, storage, free, paid

    def __call__(self, run: dict[str, Any], progress: Callable[..., None], cancelled: Callable[[], bool]) -> dict[str, Any]:
        mode = self.db.get_data(run["run_id"], "mode")
        if mode is None:
            mode = self.cfg.mode
            self.db.put_data(run["run_id"], "mode", mode)
        return (self.free if mode == "free" else self.paid)(run, progress, cancelled)
