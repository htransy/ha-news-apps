import asyncio
from types import SimpleNamespace as NS

import pytest
from app.providers.base import Hit, ProviderError, SearchProvider
from app.providers.llm import AnthropicLLM, GeminiLLM, OpenAILLM
from app.providers.papers import Arxiv, Crossref, EuropePMC, GitHubReleases
from app.providers.search import BraveSearch, FallbackSearch, TavilySearch
from app.research.classify import is_beta

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}


class FakeHttp:
    retries = 0

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def json(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.reply


def ask(llm):
    return asyncio.run(llm.complete_json(purpose="extract", system="s", user="u", schema=SCHEMA,
                                         context={"bí mật": 1}))


def openai(text, status="completed", kind="output_text"):
    return {"status": status, "output": [{"type": "message", "content": [{"type": kind, "text": text}]}]}


def test_openai():
    fake = FakeHttp(openai('{"a": 1}'))
    assert ask(OpenAILLM(fake, "khóa", "m")) == {"a": 1}
    body = fake.calls[0][2]["json"]
    assert body["store"] is False
    assert "bí mật" not in str(body)
    for bad in (openai("không phải json"), openai('{"a": "chữ"}'), openai("{}"), openai("", kind="refusal"),
                openai("", status="incomplete")):
        with pytest.raises(ProviderError):
            ask(OpenAILLM(FakeHttp(bad), "k", "m"))


def test_gemini():
    ok = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"text": "nghĩ", "thought": True}, {"text": '{"a": 2}'}]}}]}
    fake = FakeHttp(ok)
    assert ask(GeminiLLM(fake, "khóa", "models/g")) == {"a": 2}
    assert "khóa" not in fake.calls[0][1]  # khóa ở header, không ở URL
    for bad in ({}, {"candidates": [{"finishReason": "SAFETY"}]}):
        with pytest.raises(ProviderError):
            ask(GeminiLLM(FakeHttp(bad), "k", "g"))


@pytest.mark.parametrize(("model", "beta"), [("claude-opus-5-6", True), ("claude-haiku-5-5", False)])
def test_anthropic(model, beta):
    seen = []

    def create(tag):
        async def call(**kw):
            seen.append((tag, kw))
            return NS(stop_reason="end_turn", content=[NS(type="text", text='{"a": 3}')])
        return call
    client = NS(messages=NS(create=create("ga")), beta=NS(messages=NS(create=create("beta"))))
    assert ask(AnthropicLLM("k", model, 0, client)) == {"a": 3}
    assert seen[0][0] == ("beta" if beta else "ga")
    assert ("fallbacks" in seen[0][1]) is beta


def test_search_adapters():
    b = FakeHttp({"web": {"results": [{"url": "https://a.com", "title": "t", "page_age": "2026-12-23"}]}})
    hits = asyncio.run(BraveSearch(b, "khóa").search("q", days=3, count=10))
    assert (hits[0].url, hits[0].published) == ("https://a.com", "2026-12-23")
    assert "khóa" not in str(b.calls[0][2]["params"])
    t = FakeHttp({"results": [{"url": "https://b.com", "content": "c"}]})
    assert asyncio.run(TavilySearch(t, "k").search("q", days=3, count=10))[0].snippet == "c"

    class Dead(SearchProvider):
        name = "dead"

        async def search(self, query, *, days, count):
            raise ProviderError("RATE_LIMITED")

    class Live(SearchProvider):
        name = "live"

        async def search(self, query, *, days, count):
            return [Hit("https://c.com", "c")]
    f = FallbackSearch(Dead(), Live())
    assert asyncio.run(f.search("q", days=1, count=1))[0].url == "https://c.com"
    assert f.name == "live"


def test_paper_adapters():
    e = FakeHttp({"resultList": {"result": [
        {"doi": "10.1/x", "title": "T", "abstractText": "<b>ab</b> " * 100, "source": "PPR",
         "firstPublicationDate": "2026-12-22"}, {"title": "ngắn", "abstractText": "x"}]}})
    hits = asyncio.run(EuropePMC(e).search('JOURNAL:"X"', days=3, count=5))
    assert [(x.url, x.source_type) for x in hits] == [("https://doi.org/10.1/x", "PREPRINT")]
    c = FakeHttp({"message": {"items": [{"DOI": "10.1/y", "title": ["Y"],
                                         "published": {"date-parts": [[2026, 12, 2]]}},
                                        {"DOI": "10.1/z", "title": [],
                                         "published": {"date-parts": [[2026, 12]]}}]}})
    hits = asyncio.run(Crossref(c).search("J", days=3, count=5))
    assert [x.published for x in hits] == ["2026-12-02", None]


def test_github_releases():
    fake = FakeHttp([
        {"html_url": "https://github.com/a/b/releases/tag/2", "name": "2.0", "prerelease": True,
         "published_at": "2026-12-23T00:00:00Z", "body": "x"},
        {"html_url": "u", "name": "nháp", "draft": True}])
    hits = asyncio.run(GitHubReleases(fake).search("a/b", days=3, count=5))
    assert [(h.title, h.publisher) for h in hits] == [("b 2.0 (pre-release)", "a/b")]
    assert is_beta(hits[0].title)


def test_arxiv_is_paced(monkeypatch):
    waits = []

    async def sleep(s):
        waits.append(s)
    monkeypatch.setattr("app.providers.papers.asyncio.sleep", sleep)

    class Fetcher:
        async def fetch(self, url, *, feed=False):
            return NS(text="<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>T</title>"
                           "<link href='http://arxiv.org/abs/1'/></entry></feed>")

    async def go():
        a = Arxiv(Fetcher())
        return await asyncio.gather(a.search("cat:x", days=1, count=1), a.search("cat:y", days=1, count=1))
    out = asyncio.run(go())
    assert out[0][0].url == "https://arxiv.org/abs/1"
    assert waits[0] == 0
    assert waits[1] > 2.5
