import asyncio
import socket

import pytest
from aiohttp import web
from app.providers import http as h
from app.providers.base import ProviderError
from app.providers.feeds import parse_feed
from app.providers.resilience import CircuitBreaker, with_retry


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.1", "192.168.1.10", "172.30.32.2", "169.254.169.254", "0.0.0.0", "::1",
    "fe80::1", "fc00::1", "::ffff:192.168.1.1", "2002:c0a8:0101::1", "64:ff9b::c0a8:101", "224.0.0.1",
    "100.64.0.1", "x"])
def test_private_addresses(ip):
    assert not h.is_public_ip(ip)


def test_public_addresses():
    assert h.is_public_ip("8.8.8.8")
    assert h.is_public_ip("2606:4700:4700::1111")


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://a.com/x", "http://localhost/", "http://127.0.0.1/", "http://[::1]/",
    "http://192.168.1.1/", "http://homeassistant.local/", "http://supervisor/services/mqtt",
    "https://user:pw@a.com/", "https://a.com:8123/", "http://2130706433/", "http://0x7f.1/",
    "gopher://a.com", "//a.com", ""])
def test_blocked_urls(url):
    with pytest.raises(ProviderError) as e:
        h.check_url(url)
    assert e.value.code == "URL_BLOCKED"


def test_dns_rebinding_blocked(monkeypatch):
    async def go():
        loop = asyncio.get_running_loop()

        async def fake(*_a, **_k):
            return [(socket.AF_INET, 1, 6, "", ("192.168.1.5", 443))]
        monkeypatch.setattr(loop, "getaddrinfo", fake)
        client = h.HttpClient(5, 0, 2)
        try:
            with pytest.raises(ProviderError) as e:
                await h.SafeFetcher(client).fetch("https://public-looking.com/")
            assert e.value.code == "URL_BLOCKED"
        finally:
            await client.close()
    asyncio.run(go())


def _serve(monkeypatch, routes, job):
    """Chạy máy chủ HTTP thật ở 127.0.0.1; chỉ nới kiểm tra địa chỉ cho đúng máy chủ thử này."""
    async def go():
        app = web.Application()
        for path, fn in routes.items():
            app.router.add_get(path, fn)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        real = h.check_url
        base = f"http://127.0.0.1:{port}"
        monkeypatch.setattr(h, "check_url",
                            lambda u: "test" if u.startswith(base) else real(u))
        client = h.HttpClient(3, 0, 4)
        try:
            return await job(h.SafeFetcher(client), base)
        finally:
            await client.close()
            await runner.cleanup()
    return asyncio.run(go())


def test_fetcher_limits(monkeypatch):
    async def page(_r):
        return web.Response(text="<p>ok</p>", content_type="text/html")

    async def binary(_r):
        return web.Response(body=b"MZ", content_type="application/octet-stream")

    async def big(_r):
        return web.Response(text="x" * (h.MAX_BYTES + 10), content_type="text/html")

    async def to_private(_r):
        raise web.HTTPFound("http://192.168.1.1/admin")

    async def loop(_r):
        raise web.HTTPFound("/loop")

    async def robots(_r):
        return web.Response(text="User-agent: *\nDisallow: /secret")

    async def job(f, base):
        assert "ok" in (await f.fetch(base + "/page")).text
        out = {}
        for path in ("binary", "big", "private", "loop", "secret", "missing"):
            with pytest.raises(ProviderError) as e:
                await h.SafeFetcher(f.client).fetch(f"{base}/{path}")
            out[path] = e.value.code
        return out
    codes = _serve(monkeypatch, {"/page": page, "/binary": binary, "/big": big, "/private": to_private,
                                 "/loop": loop, "/secret": page, "/robots.txt": robots}, job)
    assert codes == {"binary": "MIME_BLOCKED", "big": "TOO_LARGE", "private": "URL_BLOCKED",
                     "loop": "TOO_MANY_REDIRECTS", "secret": "ROBOTS_DISALLOWED", "missing": "HTTP_404"}


def test_retry_and_circuit_breaker():
    async def go():
        waits, calls = [], []

        async def sleep(s):
            waits.append(s)

        async def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise ProviderError("RATE_LIMITED", retryable=True, retry_after=7)
            return "ok"
        assert await with_retry(flaky, retries=3, breaker=CircuitBreaker(), sleep=sleep) == "ok"
        assert len(waits) == 2
        assert all(7 <= w <= 7.5 for w in waits)

        br, n = CircuitBreaker(threshold=2), []

        async def dead():
            n.append(1)
            raise ProviderError("HTTP_500")
        for _ in range(5):
            with pytest.raises(ProviderError):
                await with_retry(dead, retries=0, breaker=br, sleep=sleep)
        assert len(n) == 2  # mạch mở, không gọi thêm
    asyncio.run(go())


def test_feeds():
    rss = """<rss><channel><item><title>A &amp; B</title><link>https://a.com/1</link>
    <pubDate>Wed, 23 Dec 2026 06:15:00 +0700</pubDate><description>&lt;b&gt;x&lt;/b&gt;</description></item>
    </channel></rss>"""
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>
    <link rel="self" href="https://a.com/self"/><link href="https://a.com/2"/>
    <updated>2026-12-23T00:00:00Z</updated><published>2026-12-20T00:00:00Z</published></entry></feed>"""
    a, b = parse_feed(rss)[0], parse_feed(atom)[0]
    assert (a.title, a.url, a.snippet) == ("A & B", "https://a.com/1", "x")
    assert (b.url, b.published) == ("https://a.com/2", "2026-12-20T00:00:00Z")
    bomb = '<!DOCTYPE x [<!ENTITY a "aa"><!ENTITY b "&a;&a;">]><rss><item><title>&b;</title></item></rss>'
    for bad in (bomb, "<rss><item>", "không phải xml"):
        with pytest.raises(ProviderError):
            parse_feed(bad)
