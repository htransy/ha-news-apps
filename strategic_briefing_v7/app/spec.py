"""Giai đoạn 0: nạp nguyên vẹn handoff.md, băm SHA-256, kiểm tra tính đầy đủ."""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

HANDOFF_CODES = (
    "H-20261110-01",
    "H-20261110-02",
    "H-20261110-03",
    "H-20261110-04",
    "H-20261110-05",
    "H-20261110-06",
    "H-20261110-07",
    "H-20261111-01",
    "H-20261111-02",
    "H-20261124-01",
    "H-20261124-02",
)
# Giới hạn an toàn để đặc tả cùng bằng chứng còn nằm trong cửa sổ ngữ cảnh.
MAX_SPEC_BYTES = 400_000


class SpecError(RuntimeError):
    pass


@dataclass(frozen=True)
class Spec:
    text: str
    sha256: str
    version: str
    codes: dict[str, str]


def ensure_seeded(path: Path, seed: Path) -> bool:
    """Chép đặc tả có sẵn nếu có (image công khai không kèm tệp này). Không bao giờ ghi đè bản của người dùng."""
    if path.exists() or not seed.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)
    return True


def load(path: Path) -> Spec:
    if not path.exists():
        raise SpecError(f"Chưa có đặc tả. Chép handoff.md vào {path} (thư mục app_configs của app này trên Home Assistant)")
    raw = path.read_bytes()
    if len(raw) > MAX_SPEC_BYTES:
        raise SpecError(f"Đặc tả {len(raw)} byte vượt giới hạn {MAX_SPEC_BYTES}; dừng, không cắt bớt")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise SpecError(f"Đặc tả không phải UTF-8: {e}") from e
    codes = {m.group(1): m.group(2).strip() for m in re.finditer(r"^## (H-\d{8}-\d{2}),[^\n]*\n(.*?)(?=^## |^# |^---|\Z)", text, re.M | re.S)}
    missing = [c for c in HANDOFF_CODES if c not in codes]
    if missing:
        raise SpecError(f"Đặc tả thiếu mã nhiệm vụ {', '.join(missing)}; có thể bị cắt")
    parts = set(re.findall(r"^## PHẦN (\d)\.", text, re.M))
    if parts != set("123456789"):
        raise SpecError("Đặc tả không đủ định nghĩa 9 phần; có thể bị cắt")
    m = re.search(r"Phiên bản hợp nhất:\*\*\s*(V[\d.]+)", text)
    return Spec(text, hashlib.sha256(raw).hexdigest(), m.group(1).rstrip(".") if m else "không rõ", codes)
