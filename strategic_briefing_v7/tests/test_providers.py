"""Adapter với client giả, đúng hình dạng phản hồi trong tài liệu chính thức. Không gọi mạng."""

import json
from types import SimpleNamespace as N

import anthropic
import httpx2
import pytest

from app.config import Config
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import BudgetExceeded, Meter, ProviderError
from app.providers.openai_provider import OpenAIProvider


class Stream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        if isinstance(self.msg, Exception):
            raise self.msg
        return self.msg


def msg(content, stop="end_turn", container=None):
    return N(
        content=content,
        stop_reason=stop,
        id="msg_1",
        _request_id="req_1",
        container=container,
        usage=N(input_tokens=10, output_tokens=5, cache_read_input_tokens=100, cache_creation_input_tokens=0, server_tool_use=N(web_search_requests=2)),
    )


def claude(*msgs, **cfg):
    sent, queue = [], list(msgs)

    def stream(**kw):
        sent.append({**kw, "messages": list(kw["messages"])})
        return Stream(queue.pop(0))

    c = Config(mode="paid", anthropic_api_key="k", **cfg)
    m = Meter(c)
    return AnthropicProvider(c, m, N(beta=N(messages=N(stream=stream)))), sent, m


SEARCH = N(type="web_search_tool_result", content=[N(url="https://sjc.com.vn/", title="SJC", page_age="December 22, 2026")])
FETCH = N(type="web_fetch_tool_result", content=N(type="web_fetch_result", url="https://cafef.vn/acb", content=N(title="ACB", source=N(type="text", data="ACB 23,45"))))
TEXT = N(type="text", text="Giá ACB", citations=[N(url="https://cafef.vn/acb", title="ACB", cited_text="ACB đóng cửa 23,45")])


def test_claude_research_collects_only_tool_sources_and_resumes():
    err = N(type="web_search_tool_result", content=N(type="web_search_tool_result_error", error_code="max_uses_exceeded"))
    p, sent, m = claude(msg([SEARCH, err], "pause_turn", N(id="cont_1")), msg([FETCH, TEXT, N(type="text", text=" xem https://bia-dat.vn", citations=None)]))
    r = p.research("SPEC", "ROLE", "PROMPT")
    assert {s.url for s in r.sources} == {"https://sjc.com.vn/", "https://cafef.vn/acb"}
    acb = next(s for s in r.sources if "acb" in s.url)
    assert "23,45" in acb.text and acb.cited == ["ACB đóng cửa 23,45"]
    assert sent[1]["container"] == "cont_1" and sent[1]["messages"][-1]["role"] == "assistant"
    assert sent[0]["system"][0]["text"] == "SPEC" and sent[0]["system"][0]["cache_control"]
    assert sent[0]["model"] == "claude-sonnet-5-6" and "thinking" not in sent[0] and "tool_choice" not in sent[0]
    assert m.total["requests"] == 2 and m.total["searches"] == 4


@pytest.mark.parametrize(
    "m,text,retry",
    [
        (msg([], "refusal"), "từ chối", False),
        (msg([], "max_tokens"), "bị cắt", False),
        (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x")), "Không kết nối", True),
        (anthropic.InternalServerError("lỗi", response=httpx2.Response(500, request=httpx2.Request("POST", "https://x")), body=None), "500", True),
        (anthropic.AuthenticationError("sai", response=httpx2.Response(401, request=httpx2.Request("POST", "https://x")), body=None), "API key", False),
    ],
)
def test_claude_errors(m, text, retry):
    p, _, _ = claude(m)
    with pytest.raises(ProviderError, match=text) as e:
        p.write("S", "R", "P")
    assert e.value.retryable is retry


def test_claude_pause_limit():
    p, sent, _ = claude(*[msg([SEARCH], "pause_turn")] * 5, max_requests_per_module=2)
    with pytest.raises(ProviderError, match="2 lượt"):
        p.research("S", "R", "P")
    assert len(sent) == 2


def test_claude_structured_retry_once_on_schema_failure():
    good = msg([N(type="text", text='{"a": 1}')])
    p, sent, _ = claude(msg([], "schema_enforcement_failed"), good)
    assert p.structured("S", "R", "P", {"type": "object"}, "x").structured_data == {"a": 1}
    assert sent[0]["output_config"]["format"]["type"] == "json_schema" and "tools" not in sent[0]
    p, sent, _ = claude(*[msg([], "schema_enforcement_failed")] * 3)
    with pytest.raises(ProviderError):
        p.structured("S", "R", "P", {}, "x")
    assert len(sent) == 2


def test_budget_blocks_next_call():
    p, sent, m = claude(msg([TEXT]), msg([TEXT]), max_cost_usd=0.01)
    p.write("S", "R", "P")
    with pytest.raises(BudgetExceeded):
        p.write("S", "R", "P")
    assert len(sent) == 1


def gpt(resp):
    sent = []
    c = Config(mode="paid", provider="openai", openai_api_key="k")
    return OpenAIProvider(c, Meter(c), N(responses=N(create=lambda **k: sent.append(k) or resp))), sent


def test_openai_research_sources():
    out = [
        N(type="web_search_call", action=N(type="search", sources=[N(url="https://a.vn/1")])),
        N(type="web_search_call", action=N(type="open_page", url="https://b.vn/2")),
        N(type="message", content=[N(type="output_text", text="x", annotations=[N(type="url_citation", url="https://a.vn/1", title="A", start_index=0, end_index=1)])]),
    ]
    r = N(output=out, status="completed", id="resp_1", output_text="x", usage=N(input_tokens=10, output_tokens=2, input_tokens_details=N(cached_tokens=4)))
    p, sent = gpt(r)
    res = p.research("SPEC", "R", "P")
    assert {s.url: s.title for s in res.sources} == {"https://a.vn/1": "A", "https://b.vn/2": ""}
    assert all(not s.cited for s in res.sources)  # văn bản mô hình viết không phải bằng chứng
    assert sent[0]["include"] == ["web_search_call.action.sources"] and sent[0]["tools"] == [{"type": "web_search"}]
    assert p.meter.total["input_tokens"] == 6 and p.meter.total["searches"] == 2


def test_openai_incomplete():
    r = N(output=[], status="incomplete", incomplete_details=N(reason="max_output_tokens"), id="r", output_text="", usage=N(input_tokens=1, output_tokens=1))
    with pytest.raises(ProviderError, match="max_output_tokens"):
        gpt(r)[0].write("S", "R", "P")


def test_schemas_are_strict():
    from app import prompts as P
    from app.research.modules import MODULES

    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
            [walk(v) for v in s["properties"].values()]
        elif s.get("type") == "array":
            walk(s["items"])
        assert not {"nullable", "minimum", "maximum"} & set(s)

    for s in (P.PLAN_SCHEMA, P.FRONT_SCHEMA, P.REVIEW_SCHEMA, P.HANDOFF_SCHEMA, *(P.extract_schema(m) for m in MODULES)):
        json.dumps(s)
        walk(s)
