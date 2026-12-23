"""Phân loại bằng quy tắc: loại nguồn, trạng thái phát hành, tài chính, tiếng Việt, ngày."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from .catalog import DOMAIN_TYPES

# ---- Loại nguồn ----------------------------------------------------------------
_COMMENTARY = re.compile(
    r"^\s*(news & views|comment|commentary|editorial|perspective|opinion|correspondence|"
    r"research highlights?|world view|viewpoint|in brief|book review|q&a)\s*[:|–-]|"
    r"\|\s*(news & views|comment|editorial|perspective|opinion|research highlight)\b", re.I)
_CORRECTION = re.compile(r"\b(author correction|publisher correction|erratum|corrigendum|"
                         r"retraction note)\b", re.I)
_RUMOR = re.compile(r"\b(rumou?rs?|leak(s|ed)?|allegedly|reportedly|tipster|renders? (show|reveal)|"
                    r"tin đồn|rò rỉ)\b", re.I)


def source_type(url: str, title: str = "", hint: str = "") -> str:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    kind = hint
    if not kind:
        parts = host.split(".")
        kind = next((DOMAIN_TYPES[d] for i in range(len(parts) - 1)
                     if (d := ".".join(parts[i:])) in DOMAIN_TYPES), "UNKNOWN")
        if kind == "UNKNOWN" and re.search(r"(\.edu|\.ac\.[a-z]{2}|\.gov(\.[a-z]{2})?)$", host):
            kind = "OFFICIAL"
    # Trang tin của tạp chí Nature (d41586-) không phải công trình nghiên cứu.
    if kind == "PEER_REVIEWED" and ("/d41586-" in url or _COMMENTARY.search(title)):
        return "COMMENTARY"
    if kind in ("PRESS", "INDUSTRY", "UNKNOWN") and _RUMOR.search(title):
        return "RUMOR"
    return kind


def is_correction(title: str) -> bool:
    return bool(_CORRECTION.search(title))


# ---- Trạng thái phát hành --------------------------------------------------------
_BETA = re.compile(r"\b(beta|alpha|nightly|canary|release candidate|developer preview|"
                   r"public preview|early access|technical preview|pre-?release|thử nghiệm)\b|"
                   r"\d(\.\d+)*[-.]?(b|rc|beta|alpha|dev)[-.]?\d+\b", re.I)
_SALE = re.compile(r"\b(on sale|now available|available (now|today|for purchase|to (buy|order))|"
                   r"in stores|buy (it )?now|goes on sale|went on sale|mở bán|đang bán)\b", re.I)
_SHIP = re.compile(r"\b(now shipping|shipping (now|today)|began shipping|starts? shipping|"
                   r"deliver(y|ies) (began|started|have begun)|giao hàng)\b", re.I)
_PREORDER = re.compile(r"\b(pre-?orders?|đặt trước)\b", re.I)
_RELEASED = re.compile(r"\b(released?|general availability|generally available|stable|"
                       r"rolling out|phát hành)\b", re.I)


def is_beta(text: str) -> bool:
    return bool(_BETA.search(text))


def verify_release_state(proposed: str, title: str, text: str, kind: str) -> tuple[str, str]:
    """Đối chiếu trạng thái AI đề xuất với văn bản. Trả về (trạng thái, lý do sửa nếu có)."""
    if proposed == "STABLE":
        if is_beta(title):
            return "BETA", "Tiêu đề ghi bản thử nghiệm nhưng AI gán bản ổn định"
        if not _RELEASED.search(title + " " + text) and not re.search(r"\d+\.\d+", title):
            return "ANNOUNCED", "Nguồn không ghi đã phát hành"
    if proposed == "ON_SALE" and not _SALE.search(text) and not _SHIP.search(text):
        new = "PREORDER" if _PREORDER.search(text) else "ANNOUNCED"
        return new, "Nguồn không ghi đã mở bán"
    if proposed == "SHIPPING" and not _SHIP.search(text):
        new = "ON_SALE" if _SALE.search(text) else "ANNOUNCED"
        return new, "Nguồn không ghi đang giao hàng"
    if proposed == "PREORDER" and not _PREORDER.search(text):
        return "ANNOUNCED", "Nguồn không ghi nhận đặt trước"
    if kind == "software" and proposed == "UNKNOWN" and is_beta(title):
        return "BETA", "Tiêu đề ghi bản thử nghiệm"
    return proposed, ""


_FILLER = re.compile(
    r"\$[\d,.]+ off|\b\d+% off|\bdeals?\b|\bgift guide|\broundup\b|\btips and (tricks|prompts)|"
    r"\b(our|\w+[’']s) (favou?rite|best)\b|\bbest .{3,40} of 20\d\d|\b(new|all-time) low\b|"
    r"\[(video|infographic|photos?|gallery)\]|^APOD\b", re.I)


def is_filler(title: str) -> bool:
    """Quảng cáo giảm giá, bài tổng hợp, bài ảnh: không phải diễn biến mới."""
    return bool(_FILLER.search(title))


def stated_release(text: str) -> set[str]:
    """Các trạng thái phát hành mà chính nguồn có nêu (dòng đầu của văn bản là tiêu đề)."""
    out = set()
    if is_beta(text.split("\n", 1)[0]):
        out.add("BETA")
    elif _RELEASED.search(text):
        out.add("STABLE")
    if _SALE.search(text):
        out.add("ON_SALE")
    if _SHIP.search(text):
        out.add("SHIPPING")
    return out or {"ANNOUNCED"}


_NOT = r"(?<!chưa )(?<!chưa có )(?<!không có )(?<!chưa ra )(?<!chưa được )(?<!không )(?<!sẽ )(?<!sắp )(?<!dự kiến )"
_SAY_STABLE = re.compile(_NOT + r"(bản|phiên bản)( phát hành)? (ổn định|chính thức)", re.I)
_SAY_SALE = re.compile(_NOT + r"(đã mở bán|đang (được )?bán|đã lên kệ|đã bán ra|"
                       r"bắt đầu giao hàng|đang giao hàng)", re.I)


def release_conflict(claim: str, states: set[str]) -> str:
    """Tuyên bố nói ổn định/mở bán nhưng không bằng chứng nào được trích dẫn xác nhận."""
    if _SAY_STABLE.search(claim) and "STABLE" not in states and (
            states & {"BETA", "PROPOSAL", "ANNOUNCED", "RUMOR"}):
        return "STABLE_VS_BETA"
    if _SAY_SALE.search(claim) and not states & {"ON_SALE", "SHIPPING"}:
        return "ANNOUNCED_VS_SALE"
    return ""


# ---- Nội dung tài chính bị cấm ------------------------------------------------------
_FINANCE = re.compile(
    r"cổ phiếu|chứng khoán|vốn hóa|dòng tiền|lãi suất|lợi suất trái phiếu|chính sách tiền tệ|"
    r"giá mục tiêu|chốt lời|cắt lỗ|cổ tức|định giá (doanh nghiệp|công ty|cổ)|"
    r"khuyến nghị (mua|bán) (vào|ra|cổ)|nhà đầu tư nên|"
    r"\b(EV/EBITDA|P/E|P/S|EPS|IPO|NASDAQ|NYSE|stock price|share price|shares (rose|fell|jumped|"
    r"dropped|surged)|market cap(itali[sz]ation)?|price target|earnings (call|report|per share)|"
    r"dividend|interest rates?|hedge fund|wall street|valuation of|buy rating)\b", re.I)


def finance_terms(text: str) -> list[str]:
    return sorted({m.group().lower() for m in _FINANCE.finditer(text)})


# ---- Tiếng Việt ---------------------------------------------------------------------
_VN_CHAR = re.compile(r"[ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ]", re.I)


def is_vietnamese(text: str) -> bool:
    words = re.findall(r"[^\W\d_]+", text)
    if len(words) < 6:
        return True
    return sum(bool(_VN_CHAR.search(w)) for w in words) / len(words) >= 0.25


_HEDGE = re.compile(r"tin đồn|rò rỉ|chưa (được )?xác nhận|chưa kiểm chứng|được cho là", re.I)
_CLAIM_ORIGINAL = re.compile(r"(nghiên cứu|công trình|bài báo) gốc", re.I)


def is_hedged(text: str) -> bool:
    return bool(_HEDGE.search(text))


def claims_original(text: str) -> bool:
    return bool(_CLAIM_ORIGINAL.search(text))


# ---- Ngày ---------------------------------------------------------------------------
def parse_date(raw: str | None) -> str | None:
    """Chuẩn hóa về ISO UTC, hoặc YYYY-MM-DD nếu nguồn chỉ có ngày. Không đoán khi mơ hồ."""
    if not raw or not (raw := raw.strip()):
        return None
    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", raw):
        y, m, d = map(int, re.split(r"[-/]", raw))
        try:
            return date(y, m, d).isoformat()
        except ValueError:
            return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = parsedate_to_datetime(raw)
        except (ValueError, TypeError, IndexError):
            for fmt in ("%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y"):
                try:
                    return datetime.strptime(raw, fmt).date().isoformat()
                except ValueError:
                    continue
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def age_hours(published: str | None, now: datetime) -> float | None:
    if not published:
        return None
    if len(published) == 10:  # chỉ có ngày: tính từ cuối ngày đó theo UTC
        day = date.fromisoformat(published)
        end = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)
        hours = (now - end).total_seconds() / 3600
        # Buổi sáng ở châu Á, ngày "hôm nay" của nguồn đi trước ngày UTC một ngày: vẫn hợp lệ.
        return hours if (day - now.astimezone(UTC).date()).days > 1 else max(0.0, hours)
    return (now - datetime.fromisoformat(published)).total_seconds() / 3600


def freshness(published: str | None, now: datetime) -> str:
    """H24, D3, BACKGROUND, FUTURE hoặc UNKNOWN."""
    age = age_hours(published, now)
    if age is None:
        return "UNKNOWN"
    if age < -24:
        return "FUTURE"
    if age <= 24:
        return "H24"
    return "D3" if age <= 72 else "BACKGROUND"


FRESH_LABELS = {"H24": "24 giờ", "D3": "1 đến 3 ngày", "BACKGROUND": "Dữ kiện nền",
                "UNKNOWN": "Chưa rõ ngày", "FUTURE": "Ngày sai"}



def event_after_publication(event: str | None, published: str | None, state: str) -> bool:
    """Trạng thái nói đã xảy ra nhưng ngày sự kiện lại sau ngày đăng (cho lệch 1 ngày múi giờ)."""
    if not event or not published or state not in ("STABLE", "SHIPPING", "ON_SALE", "RESEARCH"):
        return False
    return date.fromisoformat(event[:10]) > date.fromisoformat(published[:10]) + timedelta(days=1)
