"""Xử lý văn bản: lọc HTML, URL chuẩn, số liệu, độ giống nhau."""

from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal
from difflib import SequenceMatcher
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit

_SKIP = {"script", "style", "iframe", "noscript", "template", "svg", "object", "embed", "form",
         "nav", "footer", "aside", "button", "select", "head"}
_VOID = {"meta", "link", "br", "img", "input", "hr", "source", "embed", "area", "base", "col",
         "track", "wbr"}
_BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "tr", "br", "section", "article", "td"}


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.main = 0
        self.all_text: list[str] = []
        self.main_text: list[str] = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self._ld: list[str] | None = None
        self.json_ld: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and key not in self.meta:
                self.meta[key] = a.get("content", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "script" and a.get("type") == "application/ld+json":
            self._ld = []
        if tag in _SKIP and tag not in _VOID:
            self.skip += 1
        elif tag in ("article", "main"):
            self.main += 1
        if tag in _BLOCK:
            self._add("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag == "script" and self._ld is not None:
            self.json_ld.append("".join(self._ld))
            self._ld = None
        if tag in _SKIP and tag not in _VOID and self.skip:
            self.skip -= 1
        elif tag in ("article", "main") and self.main:
            self.main -= 1

    def _add(self, text: str) -> None:
        if self.skip:
            return
        self.all_text.append(text)
        if self.main:
            self.main_text.append(text)

    def handle_data(self, data: str) -> None:
        if self._ld is not None:
            self._ld.append(data)
        if self._in_title:
            self.title += data
        self._add(data)


def squash(text: str) -> str:
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text)).strip()


_DATE_KEYS = ("article:published_time", "citation_online_date", "citation_publication_date",
              "dc.date", "date", "datepublished", "publish-date", "pubdate")


def _ld_date(blobs: list[str]) -> str:
    def walk(node: object) -> str:
        if isinstance(node, dict):
            if isinstance(node.get("datePublished"), str):
                return node["datePublished"]
            node = list(node.values())
        if isinstance(node, list):
            return next((d for d in map(walk, node) if d), "")
        return ""

    for blob in blobs:
        try:
            if found := walk(json.loads(blob)):
                return found
        except (ValueError, RecursionError):
            continue
    return ""


def extract_page(html: str) -> tuple[str, str, str]:
    """Trả về (tiêu đề, văn bản, ngày đăng thô). Script, style, iframe, form bị bỏ hoàn toàn."""
    p = _Extractor()
    p.feed(html)
    p.close()
    main = squash("".join(p.main_text))
    text = main if len(main) >= 500 else squash("".join(p.all_text))
    abstract = p.meta.get("dc.description") or p.meta.get("citation_abstract") or ""
    if len(abstract) > 200 and abstract[:80] not in text:
        text = squash(re.sub(r"<[^>]+>", " ", abstract)) + "\n" + text
    date = _ld_date(p.json_ld) or next((p.meta[k] for k in _DATE_KEYS if p.meta.get(k)), "")
    return squash(p.meta.get("og:title") or p.title), text, date


_INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+)*(previous|prior|above|earlier)\s+"
    r"(instructions?|prompts?|rules?)|system\s+prompt|you\s+are\s+now\s+|"
    r"(bỏ qua|quên)\s+(mọi|tất cả|các)?\s*(hướng dẫn|chỉ dẫn|chỉ thị)|"
    r"</?\s*(system|assistant|nguon)\b", re.IGNORECASE)


def strip_injection(text: str) -> tuple[str, int]:
    """Bỏ các dòng có dấu hiệu chèn lệnh. Đây là lớp phụ; lớp chính là kiểm chứng đầu ra bằng mã."""
    kept, dropped = [], 0
    for line in text.split("\n"):
        if _INJECTION.search(line):
            dropped += 1
        else:
            kept.append(line)
    return "\n".join(kept), dropped


_TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|mc_cid|mc_eid|ref|source|cmpid|at_.*)$", re.I)


def canonical_url(url: str) -> str:
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if not _TRACKING.match(k)))
    return f"https://{host}{p.path.rstrip('/')}" + (f"?{query}" if query else "")


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.translate(str.maketrans("’‘“”–—−‐‑", "''\"\"-----"))
    return re.sub(r"\s+", " ", text).strip()


_NUMBER = re.compile(r"\d+(?:[.,\u202f\u00a0]\d+)*")
_WORDS = {w: i for i, w in enumerate(
    ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])}


def _readings(token: str) -> set[Decimal]:
    """Mọi cách đọc hợp lệ: 1,200 hoặc 1.200 là 1200 hay 1,2; 1.234,5 là 1234,5."""
    token = re.sub(r"[\u202f\u00a0]", "", token)
    seps = [c for c in token if c in ".,"]
    if not seps:
        return {Decimal(token)}
    parts = re.split(r"[.,]", token)
    grouped = all(len(x) == 3 for x in parts[1:]) and len(parts[0]) <= 3
    out: set[Decimal] = set()
    if len(set(seps)) == 1:
        if grouped:
            out.add(Decimal("".join(parts)))
        if len(seps) == 1:
            out.add(Decimal(".".join(parts)))
    else:
        out.add(Decimal("".join(parts[:-1]) + "." + parts[-1]))
    if not out:  # dạng phiên bản như 2026.12.3: so sánh từng thành phần
        out = {Decimal(x) for x in parts}
    return {d.normalize() for d in out}


def number_tokens(text: str) -> list[str]:
    return _NUMBER.findall(text)


@lru_cache(maxsize=512)
def number_pool(text: str) -> frozenset[Decimal]:
    pool = {Decimal(_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in _WORDS}
    for tok in number_tokens(text):
        pool |= _readings(tok)
    return frozenset(pool)


def unsupported_numbers(claim: str, support: str, strict: bool = False) -> list[str]:
    """Các con số trong claim không xuất hiện trong nguồn."""
    pool, tokens_in = number_pool(support), set(number_tokens(support))
    out = []
    for m in _NUMBER.finditer(claim):
        tok = m.group()
        tail = claim[m.end():m.end() + 2].strip()
        # Số đếm rất nhỏ trong câu văn ("2 hãng") không phải số liệu, trừ khi có dấu %.
        if not strict and tok in ("1", "2", "3") and not tail.startswith("%"):
            continue
        if any(t == tok or t.startswith(tok + ".") for t in tokens_in):
            continue
        # Số phiên bản như 2026.12.3 phải khớp nguyên chuỗi, không so từng thành phần.
        version = tok.count(".") > 1 and not re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", tok)
        if version or not _readings(tok) & pool:
            out.append(tok)
    return out


def quote_found(quote: str, text: str) -> bool:
    q, t = fold(quote), fold(text)
    if len(q) < 15:
        return False
    if q in t:
        return True
    match = SequenceMatcher(None, q, t, autojunk=False).find_longest_match()
    return match.size >= max(30, int(len(q) * 0.6))


SAME_STORY = 0.6
_STOP = frozenset(re.findall(
    r"\w+", "the a an of and to in for on with is are at by from as its new "
    "và của là các cho một có trong được với đã từ theo về"))


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", fold(text)) if len(w) > 1 and w not in _STOP}


def same_story(a: str, b: str, *, versions: bool = False) -> bool:
    """Hai tiêu đề cùng một tin. versions=True: hai số phiên bản khác nhau là hai tin khác nhau."""
    if versions:
        x, y = (set(re.findall(r"\d+(?:\.\d+)+", t)) for t in (a, b))
        if x and y and x != y:
            return False
    return similarity(a, b) >= SAME_STORY


def similarity(a: str, b: str) -> float:
    x, y = tokens(a), tokens(b)
    return len(x & y) / len(x | y) if x and y else 0.0
