"""Đọc số theo cả kiểu Việt Nam và kiểu Anh, để đối chiếu số với trang nguồn và với báo cáo."""

from __future__ import annotations

import re

TOKEN = re.compile(r"(?<![\w.,])[-+−]?\d[\d.,\u00a0\u202f]*\d|(?<![\w.,])[-+−]?\d")
SCALES = (1.0, 1e3, 1e6, 1e9)


def readings(token: str) -> set[float]:
    """Mọi cách đọc hợp lý của một chuỗi số ('23,450' là 23450 hoặc 23,45)."""
    t = token.replace("\u00a0", "").replace("\u202f", "").replace("−", "-").lstrip("+")
    neg, t = t.startswith("-"), t.lstrip("-")
    out: set[float] = set()
    for group, dec in ((".", ","), (",", ".")):
        head, sep, tail = t.partition(dec)
        if dec in tail or (sep and not tail):
            continue
        if group in tail:
            continue
        if group in head and not re.fullmatch(rf"\d{{1,3}}(?:{re.escape(group)}\d{{3}})+", head):
            continue
        out.add(float(head.replace(group, "") + ("." + tail if tail else "")))
    return {-v for v in out} if neg else out


def parse(text: str) -> float | None:
    """Đọc một giá trị máy viết theo kiểu Anh thuần ('23450', '-1.5'); chuỗi khác trả về None."""
    try:
        v = float(text.strip())
    except (ValueError, AttributeError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def all_numbers(text: str) -> set[float]:
    out: set[float] = set()
    for m in TOKEN.finditer(text):
        out |= readings(m.group())
    return out


def near(a: float, b: float, rel: float = 1e-4) -> bool:
    return abs(a - b) <= max(1e-9, rel * max(abs(a), abs(b)))


def supported(value: float, numbers: set[float]) -> bool:
    """Giá trị có xuất hiện trong tập số không, chấp nhận đổi thang nghìn/triệu/tỷ và dấu."""
    return any(near(abs(value) / s, abs(n)) or near(abs(value) * s, abs(n)) for s in SCALES for n in numbers if n)


def vn(value: float, digits: int = 0) -> str:
    """Định dạng số kiểu Việt Nam: 12.500.000 hoặc 6,11."""
    s = f"{value:,.{digits}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")
