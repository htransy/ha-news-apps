"""Tải nguồn web an toàn: chặn SSRF, giới hạn chuyển hướng/kích thước/MIME, theo robots.txt."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import aiohttp
from aiohttp.abc import AbstractResolver

from ..version import SOFTWARE_VERSION
from .base import Fetched, ProviderError, SourceFetcher
from .resilience import CircuitBreaker, with_retry

USER_AGENT = f"TechScienceBriefing/{SOFTWARE_VERSION} (Home Assistant add-on; personal news digest)"
ROBOTS_NAME = "TechScienceBriefing"
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 4
PAGE_MIMES = {"text/html", "application/xhtml+xml", "text/plain"}
FEED_MIMES = PAGE_MIMES | {"application/rss+xml", "application/atom+xml", "application/xml",
                           "text/xml", "application/rdf+xml"}


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None) or getattr(ip, "sixtofour", None)
    if mapped is not None:
        ip = mapped
    if isinstance(ip, ipaddress.IPv6Address) and ip in ipaddress.ip_network("64:ff9b::/96"):
        return False
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> str:
    """Chỉ cho http/https, cổng chuẩn, tên miền công khai. Trả về host."""
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError as err:
        raise ProviderError("URL_BLOCKED", "cổng không hợp lệ") from err
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise ProviderError("URL_BLOCKED", "chỉ cho phép http/https")
    if parts.username or parts.password:
        raise ProviderError("URL_BLOCKED", "URL chứa thông tin đăng nhập")
    if port not in (None, 80, 443):
        raise ProviderError("URL_BLOCKED", "cổng không chuẩn")
    is_ip = ":" in host or host.replace(".", "").isdigit()
    if is_ip and not is_public_ip(host):
        raise ProviderError("URL_BLOCKED", "địa chỉ IP nội bộ")
    last = host.rsplit(".", 1)[-1]
    if not is_ip and (last.isdigit() or last.startswith("0x")):
        raise ProviderError("URL_BLOCKED", "địa chỉ IP viết khác thường")
    if not is_ip and ("." not in host or host.endswith(
            (".local", ".localhost", ".internal", ".lan", ".home", ".arpa", ".test"))):
        raise ProviderError("URL_BLOCKED", "tên máy nội bộ")
    return host


class PublicResolver(AbstractResolver):
    """Chỉ trả IP công khai. Kiểm tra ngay lúc kết nối nên chặn được DNS rebinding."""

    async def resolve(self, host: str, port: int = 0,
                      family: socket.AddressFamily = socket.AF_INET) -> list[Any]:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM, family=socket.AF_UNSPEC)
        out = []
        for fam, _, proto, _, addr in infos:
            if not is_public_ip(str(addr[0])):
                raise OSError(f"SSRF: {host} trỏ tới địa chỉ nội bộ")
            out.append({"hostname": host, "host": addr[0], "port": port, "family": fam,
                        "proto": proto, "flags": socket.AI_NUMERICHOST})
        if not out:
            raise OSError(f"Không phân giải được {host}")
        return out

    async def close(self) -> None:
        return None


class HttpClient:
    """Phiên HTTP dùng chung cho mọi truy cập ra Internet (trừ SDK của Anthropic)."""

    def __init__(self, timeout: int, retries: int, concurrency: int):
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.retries = retries
        self.sem = asyncio.Semaphore(concurrency)
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(resolver=PublicResolver(), limit=20),
                timeout=self.timeout, headers={"User-Agent": USER_AGENT},
                cookie_jar=aiohttp.DummyCookieJar(), trust_env=False)
        return self._session

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def json(self, method: str, url: str, *, timeout: float | None = None,
                   **kwargs: Any) -> Any:
        """Gọi API chính thức, chuyển mã lỗi HTTP thành ProviderError."""
        check_url(url)
        if timeout:
            kwargs["timeout"] = aiohttp.ClientTimeout(total=timeout)
        try:
            async with self.session().request(method, url, allow_redirects=False,
                                              **kwargs) as resp:
                if resp.status != 200:
                    raise http_error(resp.status, resp.headers.get("Retry-After"))
                return await resp.json(content_type=None)
        except ValueError as err:
            raise ProviderError("BAD_JSON") from err
        except (TimeoutError, aiohttp.ClientError, OSError) as err:
            raise ProviderError("NETWORK", type(err).__name__, retryable=True) from err


def http_error(status: int, retry_after: str | None = None) -> ProviderError:
    wait = float(retry_after) if retry_after and retry_after.isdigit() else None
    if status == 429:
        return ProviderError("RATE_LIMITED", retryable=True, retry_after=wait)
    if status in (401, 403):
        return ProviderError("AUTH_OR_FORBIDDEN", f"HTTP {status}")
    if status in (432, 433):
        return ProviderError("QUOTA_EXCEEDED", f"HTTP {status}")
    return ProviderError(f"HTTP_{status}", retryable=status >= 500, retry_after=wait)


class SafeFetcher(SourceFetcher):
    def __init__(self, client: HttpClient):
        self.client = client
        self._robots: dict[str, RobotFileParser | None] = {}
        self._breakers: dict[str, CircuitBreaker] = {}

    async def fetch(self, url: str, *, feed: bool = False) -> Fetched:
        host = check_url(url)
        breaker = self._breakers.setdefault(host, CircuitBreaker())
        async with self.client.sem:
            # Nguồn đơn lẻ chỉ thử lại một lần để không kéo dài lần chạy.
            return await with_retry(lambda: self._fetch(url, FEED_MIMES if feed else PAGE_MIMES),
                                    retries=min(1, self.client.retries), breaker=breaker)

    async def _fetch(self, url: str, mimes: set[str]) -> Fetched:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url)
            if not await self._robots_ok(url):
                raise ProviderError("ROBOTS_DISALLOWED")
            status, headers, body = await self._get(url, mimes)
            if status in (301, 302, 303, 307, 308):
                url = urljoin(url, headers.get("Location", ""))
                continue
            if status != 200:
                raise http_error(status, headers.get("Retry-After"))
            return Fetched(url, status, headers.get("Content-Type", "").split(";")[0].strip(),
                           body)
        raise ProviderError("TOO_MANY_REDIRECTS")

    async def _get(self, url: str, mimes: set[str]) -> tuple[int, Any, str]:
        try:
            async with self.client.session().get(url, allow_redirects=False) as resp:
                if resp.status != 200:
                    return resp.status, resp.headers, ""
                if resp.content_type not in mimes:
                    raise ProviderError("MIME_BLOCKED", resp.content_type)
                data = bytearray()
                async for chunk in resp.content.iter_chunked(65536):
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise ProviderError("TOO_LARGE")
                try:
                    text = data.decode(resp.charset or "utf-8", errors="replace")
                except LookupError:
                    text = data.decode("utf-8", errors="replace")
                return 200, resp.headers, text
        except (TimeoutError, aiohttp.ClientError, OSError) as err:
            if "SSRF" in f"{err} {getattr(err, 'os_error', '')}":
                raise ProviderError("URL_BLOCKED", "DNS trỏ về mạng nội bộ") from err
            raise ProviderError("NETWORK", type(err).__name__, retryable=True) from err

    async def _robots_ok(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                status, _, body = await self._get(origin + "/robots.txt", {"text/plain"})
                if status == 200 and parser:
                    parser.parse(body.splitlines())
                else:
                    parser = None  # không có robots.txt đọc được: coi như không hạn chế
            except ProviderError as err:
                if err.code == "URL_BLOCKED":
                    raise
                parser = None
            self._robots[origin] = parser
        rules = self._robots[origin]
        return rules is None or rules.can_fetch(ROBOTS_NAME, url)
