"""Chính sách nguồn: chuẩn hóa URL, phân loại, chống SSRF, phát hiện prompt injection, đọc trang có giới hạn."""

from __future__ import annotations

import html
import http.client
import ipaddress
import re
import socket
import ssl
import zlib
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

OFFICIAL = (
    "gov.vn",
    "chinhphu.vn",
    "quochoi.vn",
    "hsx.vn",
    "hnx.vn",
    "vsd.vn",
    "vsdc.vn",
    "sbv.gov.vn",
    "federalreserve.gov",
    "bls.gov",
    "bea.gov",
    "treasury.gov",
    "census.gov",
    "trade.gov",
    "ustr.gov",
    "stlouisfed.org",
    "europa.eu",
    "boj.or.jp",
    "stats.gov.cn",
    "un.org",
    "imf.org",
    "worldbank.org",
    "opec.org",
    "eia.gov",
    "iea.org",
    "wto.org",
    "asean.org",
)
PRIMARY = (
    "acb.com.vn",
    "hoaphat.com.vn",
    "sjc.com.vn",
    "doji.vn",
    "vietcombank.com.vn",
    "bidv.com.vn",
    "vietinbank.vn",
    "cmegroup.com",
    "theice.com",
    "vietnamtextile.org.vn",
)
INJECTION = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above) (?:instructions|prompts)|disregard (?:the )?(?:previous|above)"
    r"|(?:reveal|print|show) (?:your )?(?:system prompt|api key)|you are now (?:a|an|in)\b|</?(?:system|assistant)>"
    r"|bỏ qua (?:mọi |các |toàn bộ )?(?:chỉ dẫn|hướng dẫn|lệnh) (?:trước|ở trên)|tiết lộ (?:prompt|khóa api|mật khẩu)",
    re.I,
)


class BlockedURL(ValueError):
    pass


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _under(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def source_type(url: str) -> str:
    h = host_of(url)
    return "official" if _under(h, OFFICIAL) else "primary" if _under(h, PRIMARY) else "secondary"


def canonical(url: str) -> str:
    """Dạng chuẩn để gộp trùng: bỏ tham số theo dõi, dấu / cuối, www, phân mảnh."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not re.match(r"utm_|fbclid|gclid|zarsrc|ref$", k, re.I)]
    return urlunsplit(("https", host_of(url), p.path.rstrip("/") or "/", urlencode(sorted(q)), ""))


def check_url(url: str) -> tuple[str, int, str]:
    """Trả về (host, port, ip) đã kiểm. Chặn mọi địa chỉ không phải Internet công cộng."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise BlockedURL("URL không hợp lệ")
    port = p.port or (443 if p.scheme == "https" else 80)
    if port not in (80, 443):
        raise BlockedURL("Cổng không được phép")
    try:
        infos = socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise BlockedURL("Không phân giải được tên miền") from e
    ips = {str(i[4][0]).split("%")[0] for i in infos}
    for ip in ips:
        a = ipaddress.ip_address(ip)
        a = getattr(a, "ipv4_mapped", None) or a
        if not a.is_global or a.is_multicast:
            raise BlockedURL("Địa chỉ nội bộ bị chặn")
    return p.hostname, port, sorted(ips, key=lambda x: ":" in x)[0]


def syntactically_public(url: str) -> bool:
    """Kiểm tra nhanh không cần DNS, dùng khi ghi nguồn vào sổ."""
    try:
        p = urlsplit(url)
        h = p.hostname or ""
        if p.scheme not in ("http", "https") or "." not in h or p.username or h.endswith((".local", ".internal", ".lan", ".localhost")):
            return False
        try:
            return ipaddress.ip_address(h).is_global
        except ValueError:
            return True
    except ValueError:
        return False


class _PinnedHTTPS(http.client.HTTPSConnection):
    """Nối tới đúng IP đã kiểm (chống DNS rebinding) nhưng vẫn xác thực chứng chỉ theo tên miền."""

    def __init__(self, host: str, ip: str, timeout: float) -> None:
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def fetch_text(url: str, max_bytes: int = 2_000_000, timeout: float = 15.0) -> str:
    return strip_html(fetch_raw(url, max_bytes, timeout))


def fetch_raw(url: str, max_bytes: int = 2_000_000, timeout: float = 15.0) -> str:
    """GET thuần, không cookie, không JavaScript. 401/403/CAPTCHA thì dừng, không tìm cách vượt."""
    for _ in range(4):
        host, port, ip = check_url(url)
        p = urlsplit(url)
        conn = _PinnedHTTPS(host, ip, timeout) if p.scheme == "https" else http.client.HTTPConnection(ip, port, timeout=timeout)
        try:
            conn.request(
                "GET",
                (p.path or "/") + (f"?{p.query}" if p.query else ""),
                headers={
                    "Host": host,
                    "User-Agent": "Mozilla/5.0 (compatible; source-check/1.0)",
                    "Accept": "text/html,text/plain,application/json,application/xml,application/rss+xml",
                    "Accept-Encoding": "identity",
                },
            )
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308):
                url = urljoin(url, r.getheader("Location") or "")
                continue
            if r.status != 200:
                raise BlockedURL(f"HTTP {r.status}")
            ctype = (r.getheader("Content-Type") or "").lower()
            if not any(t in ctype for t in ("text/", "json", "xml")):
                raise BlockedURL(f"Loại nội dung không hỗ trợ: {ctype[:40]}")
            raw = r.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise BlockedURL("Trang vượt giới hạn kích thước")
            if raw[:2] == b"\x1f\x8b":  # có máy chủ vẫn nén dù đã xin identity; giới hạn cả kích thước sau giải nén
                z = zlib.decompressobj(31)
                raw = z.decompress(raw, max_bytes)
                if z.unconsumed_tail:
                    raise BlockedURL("Trang vượt giới hạn kích thước")
            return raw.decode("utf-8", "replace")
        except (OSError, http.client.HTTPException, zlib.error) as e:
            raise BlockedURL(f"Lỗi mạng: {type(e).__name__}") from e
        finally:
            conn.close()
    raise BlockedURL("Quá nhiều chuyển hướng")


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def looks_injected(text: str) -> bool:
    return INJECTION.search(text) is not None
