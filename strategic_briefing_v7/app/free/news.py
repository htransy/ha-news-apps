"""Tin miễn phí từ RSS công khai: đọc, lọc 24 giờ, gộp tin trùng, chia mục. Không dùng AI."""

from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from ..research.source_policy import canonical, looks_injected, strip_html, syntactically_public

log = logging.getLogger("free.news")
VN = ZoneInfo("Asia/Ho_Chi_Minh")
WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class Feed:
    publisher: str
    url: str
    intl: bool = False
    filtered: bool = False  # trang tổng hợp: chỉ giữ tin khớp một mục


FEEDS = (
    Feed("VnExpress", "https://vnexpress.net/rss/kinh-doanh.rss"),
    Feed("VnExpress", "https://vnexpress.net/rss/thoi-su.rss", filtered=True),
    Feed("Tuổi Trẻ", "https://tuoitre.vn/rss/kinh-doanh.rss"),
    Feed("Thanh Niên", "https://thanhnien.vn/rss/kinh-te.rss"),
    Feed("VietnamPlus", "https://www.vietnamplus.vn/rss/kinhte-311.rss"),
    Feed("CafeF", "https://cafef.vn/thi-truong-chung-khoan.rss"),
    Feed("CafeF", "https://cafef.vn/vi-mo-dau-tu.rss"),
    Feed("Vietstock", "https://vietstock.vn/830/chung-khoan/co-phieu.rss"),
    Feed("VnEconomy", "https://vneconomy.vn/chung-khoan.rss"),
    Feed("Dân trí", "https://dantri.com.vn/rss/kinh-doanh.rss"),
    Feed("Hà Nội Mới", "https://hanoimoi.vn/rss/kinh-te"),
    Feed("VnExpress", "https://vnexpress.net/rss/the-gioi.rss", intl=True),
    Feed("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml", intl=True),
    Feed("CNBC", "https://www.cnbc.com/id/20910258/device/rss/rss.html", intl=True),
    Feed("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", intl=True),
    Feed("ECB", "https://www.ecb.europa.eu/rss/press.html", intl=True),
)
SECTIONS = {
    "stocks": ("CHỨNG KHOÁN VÀ CỔ PHIẾU THEO DÕI", 7),
    "policy": ("KINH TẾ VÀ CHÍNH SÁCH VIỆT NAM", 8),
    "hedge": ("VÀNG, DẦU, TỶ GIÁ, LÃI SUẤT", 5),
    "textile": ("DỆT MAY, XUẤT NHẬP KHẨU", 4),
    "hanoi": ("HÀ NỘI: QUY HOẠCH, HẠ TẦNG, GIAO THÔNG", 5),
    "world": ("KINH TẾ VÀ ĐỊA CHÍNH TRỊ THẾ GIỚI", 9),
}
# Theo thứ tự ưu tiên; tin khớp mục nào trước thì vào mục đó.
RULES = (
    ("stocks", r"\b(?:ACB|HPG)\b|Hòa Phát"),
    ("hanoi", r"Hà Nội|Thủ đô|sông Hồng"),
    ("textile", r"dệt may|may mặc|xơ sợi|xuất khẩu|nhập khẩu|thuế quan|xuất nhập khẩu"),
    ("hedge", r"giá vàng|vàng miếng|vàng nhẫn|tỷ giá|giá dầu|xăng dầu|giá xăng|lãi suất|(?:giá|đồng) USD|USD tự do|Fed\b"),
    ("stocks", r"chứng khoán|cổ phiếu|VN-?Index|khối ngoại|\bHOSE\b|cổ tức"),
    ("policy", r"nghị định|thông tư|dự thảo|Chính phủ|Thủ tướng|Quốc hội|\bGDP\b|lạm phát|đầu tư công|Bộ Tài chính|Ngân hàng Nhà nước|\bthuế\b"),
)
WATCH = re.compile(RULES[0][1])
# Báo trong nước cũng đăng tin thế giới: tiêu đề nói về nước ngoài, cả tiêu đề lẫn tóm tắt không nhắc Việt Nam thì thuộc mục thế giới.
# Bỏ các chữ hay trùng tên người, địa danh trong nước (Đức, Pháp, Anh, Ý, Mỹ Đình, Phú Mỹ).
FOREIGN = re.compile(
    r"(?<!Phú )(?<!Phong )\bMỹ\b(?! (?:Đình|phẩm|thuật|Tho|Đức|Khánh|Lộc|Hào|Thủy|Xuân|Linh))"
    r"|\bnước (?:Anh|Pháp|Đức|Ý|Nga)\b|\bNga (?:và|-) Ukraine|Ấn Độ|Nhật Bản|Hàn Quốc|Triều Tiên"
    r"|Trung Quốc|Đài Loan|[Cc]hâu Âu|Trung Đông|Ukraine|\bIran\b|Israel|Vịnh Ba Tư|Nhà Trắng|\bTrump\b|\bPutin\b|Elon Musk|SpaceX|\bTesla\b"
)
DOMESTIC = re.compile(
    r"Việt|\bVN\b|VN-?Index|\bVND\b|TP\.? ?HCM|Hà Nội|Đà Nẵng|Hải Phòng|Cần Thơ|Đồng Nai|Bắc Ninh|Quảng Ninh|Tây Ninh|Hưng Yên|Phú Thọ"
    r"|Lào Cai|Thanh Hóa|Nghệ An|Khánh Hòa|trong nước|nước ta"
    r"|Bộ Tài chính(?! Mỹ)|Bộ Công Thương|Ngân hàng Nhà nước|\b(?:HOSE|HNX|UPCoM|FDI)\b"
)
# Buôn bán với nước ngoài vẫn là chuyện trong nước: "xuất khẩu tôm sang Trung Quốc".
TRADE = re.compile(r"dệt may|may mặc|xơ sợi|(?:xuất|nhập) khẩu.* (?:sang|từ|vào) ", re.I)
# "Hà Nội" thường chỉ là nơi xảy ra; mục này cần đúng chuyện quy hoạch, hạ tầng, giao thông.
HANOI_TOPIC = re.compile(
    r"quy hoạch|hạ tầng|giao thông|metro|đường sắt|vành đai|cao tốc|tuyến đường|cầu vượt|cây cầu|xây cầu|cầu (?:Trần Hưng Đạo|Tứ Liên|Ngọc Hồi|Thượng Cát)"
    r"|hầm chui|khu đô thị|chung cư|nhà ở"
    r"|tái định cư|giải phóng mặt bằng|đất đai|giá đất|sông Hồng|sân bay|xe buýt|ùn tắc|đầu tư công",
    re.I,
)
# Chỉ dùng để xếp tin quan trọng lên trước, không dùng để loại tin.
WEIGHTY = re.compile(
    r"nghị định|thông tư|nghị quyết|dự thảo|Quốc hội|Thủ tướng|GDP|lạm phát|tăng trưởng|đầu tư công|Ngân hàng Nhà nước|tín dụng|thuế|VN-?Index|khối ngoại"
    r"|quy hoạch|metro|vành đai|đường sắt|cầu Trần Hưng Đạo|Trump|Trung Quốc|Ukraine|Iran|Israel|Triều Tiên|Biển Đông|trừng phạt"
    r"|(?:phóng|bắn|tấn công).{0,20}tên lửa|tên lửa đạn đạo"
    r"|\b(?:Fed|FOMC|ECB|OPEC|tariffs?|inflation|interest rates?|central bank|recession|economy|sanctions?|oil|bonds?|China|trade|exports?|stocks?)\b",
    re.I,
)


@dataclass
class Item:
    title: str
    summary: str
    url: str
    publisher: str
    intl: bool
    published: datetime
    section: str
    also: set[str] = field(default_factory=set)  # các báo khác đăng cùng chuyện
    sid: str = ""


BYLINE = re.compile(r"^\s*\((?:Dân trí|NLĐO|PLO|TNO|TTO|Chinhphu\.vn)\)\s*[-–:]\s*")


def parse_date(text: str) -> datetime | None:
    """RFC 822 và các biến thể thực tế của báo Việt Nam. Không ghi múi giờ thì hiểu là giờ Việt Nam."""
    t = re.sub(r"\s+", " ", text.replace("\u202f", " ")).strip()
    t = re.sub(r"([+-]\d{2}):(\d{2})$", r"\1\2", t)
    try:
        d = parsedate_to_datetime(t)
    except (ValueError, TypeError, IndexError):
        for fmt in ("%m/%d/%Y %I:%M:%S %p", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
            try:
                d = datetime.strptime(t, fmt)  # noqa: DTZ007  gán múi giờ ngay bên dưới
                break
            except ValueError:
                continue
        else:
            return None
    return d if d.tzinfo else d.replace(tzinfo=VN)


def classify(title: str, feed: Feed, summary: str = "") -> str:
    if feed.intl:
        return "world"
    text = f"{title} {summary}"
    abroad = bool(FOREIGN.search(title)) and not DOMESTIC.search(text)
    for key, rx in RULES:
        if not re.search(rx, text, 0 if key == "stocks" and "ACB" in rx else re.I):
            continue
        if key == "hanoi" and not (HANOI_TOPIC.search(title) or (re.search(rx, title, re.I) and HANOI_TOPIC.search(text))):
            continue
        # Giá vàng, dầu, lãi suất vẫn ở mục riêng dù là tin nước ngoài, miễn là chính tiêu đề nói tới.
        if abroad and not WATCH.search(title) and not (key == "hedge" and re.search(rx, title, re.I)) and not (key == "textile" and TRADE.search(title)):
            continue
        return key
    if abroad:
        return "world"
    return "" if feed.filtered else "policy"


def parse_feed(raw: str, feed: Feed, now: datetime) -> list[Item]:
    if "<!ENTITY" in raw or "<!DOCTYPE" in raw[:2000]:
        raise ValueError("RSS có khai báo DTD, từ chối đọc")
    out = []
    for it in ET.fromstring(raw.lstrip("\ufeff \r\n\t").encode()).iter():  # noqa: S314  đã chặn DTD và giới hạn kích thước
        if it.tag.rsplit("}", 1)[-1] != "item":
            continue
        val = {c.tag.rsplit("}", 1)[-1]: (c.text or "") for c in it}
        title = strip_html(html.unescape(val.get("title", "")))[:250]
        summary = BYLINE.sub("", strip_html(html.unescape(val.get("description", ""))))[:300]
        url, when = val.get("link", "").strip(), parse_date(val.get("pubDate") or val.get("date") or "")
        if not title or not when or not syntactically_public(url) or re.search(r"[<>\s]", url):
            continue
        if not now - WINDOW <= when <= now + timedelta(minutes=10) or looks_injected(f"{title} {summary}"):
            continue
        if sec := classify(title, feed, summary):
            out.append(Item(title, summary, url, feed.publisher, feed.intl, when, sec))
    return out


def words(title: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"\w+", title.casefold()) if len(w) > 1)


def merge(items: list[Item]) -> list[Item]:
    """Gộp cùng URL hoặc tiêu đề giống nhau từ nửa số từ trở lên; giữ bản mới nhất, ghi nhận các báo cùng đăng."""
    kept: list[tuple[Item, frozenset[str], str]] = []
    for it in sorted(items, key=lambda x: x.published, reverse=True):
        w, url = words(it.title), canonical(it.url)
        for old, ow, ourl in kept:
            if url == ourl or (w and ow and len(w & ow) / len(w | ow) >= 0.5):
                if it.publisher != old.publisher:
                    old.also.add(it.publisher)
                break
        else:
            kept.append((it, w, url))
    return [k[0] for k in kept]


def same_topic(a: str, b: str) -> bool:
    """Lỏng hơn merge: cùng một chuyện, khác cách viết. Chỉ để nhường chỗ cho tin khác, không xóa tin."""
    x, y = words(a), words(b)
    return min(len(x), len(y)) >= 5 and len(x & y) / min(len(x), len(y)) >= 0.55


PROMO = re.compile(r"trúng (?:thưởng|iPhone|xe|vàng)|trúng .*(?:iPhone|thưởng)|khuyến mãi|quà tặng|cuộc thi|bốc thăm|ưu đãi thẻ", re.I)


def rank(it: Item) -> tuple[int, int, int, int, datetime]:
    return (int(not PROMO.search(it.title)), int(it.section == "stocks" and bool(WATCH.search(it.title))), int(bool(WEIGHTY.search(it.title))), len(it.also), it.published)


def pick(items: list[Item]) -> dict[str, list[Item]]:
    """Mỗi mục có hạn mức, mỗi báo chiếm tối đa một nửa mục để không lệch về một nguồn.

    Tin lặp chuyện đã có chỉ được lấy khi mục còn trống.
    """
    out: dict[str, list[Item]] = {}
    for key, (_, limit) in SECTIONS.items():
        pool = sorted((i for i in items if i.section == key), key=rank, reverse=True)
        chosen: list[Item] = []
        for spread, fresh in ((True, True), (False, True), (False, False)):
            for it in pool:
                if len(chosen) >= limit:
                    break
                if it in chosen or (spread and sum(c.publisher == it.publisher for c in chosen) >= (limit + 1) // 2):
                    continue
                if fresh and any(same_topic(it.title, c.title) for c in chosen):
                    continue
                chosen.append(it)
        out[key] = chosen
    return out


def collect(fetch: Callable[[str], str], now: datetime, feeds: tuple[Feed, ...] = FEEDS) -> tuple[list[Item], list[str]]:
    """Trả về (tin đã gộp, các nguồn lỗi). Một nguồn hỏng không làm hỏng cả bản tin."""

    def one(f: Feed) -> tuple[list[Item], str]:
        try:
            return parse_feed(fetch(f.url), f, now), ""
        except (ValueError, ET.ParseError) as e:  # BlockedURL là ValueError
            log.warning("RSS %s lỗi: %s", f.url, e)
            return [], f"{f.publisher} ({e})"[:160]

    with ThreadPoolExecutor(5) as pool:
        res = list(pool.map(one, feeds))
    return merge([i for items, _ in res for i in items]), [err for _, err in res if err]
