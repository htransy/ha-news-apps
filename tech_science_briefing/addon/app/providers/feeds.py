"""Đọc RSS 2.0, RSS 1.0 (RDF) và Atom bằng defusedxml."""

from __future__ import annotations

import re
from html import unescape

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .base import Hit, ProviderError


def _name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", unescape(text or "")))).strip()


def parse_feed(text: str) -> list[Hit]:
    try:
        root = ElementTree.fromstring(text.lstrip("\ufeff \r\n\t").encode("utf-8"))
    except (ElementTree.ParseError, DefusedXmlException, ValueError) as err:
        raise ProviderError("BAD_FEED", type(err).__name__) from err
    hits = []
    for node in root.iter():
        if _name(str(node.tag)) not in ("item", "entry"):
            continue
        link, title, summary = "", "", ""
        dates: dict[str, str] = {}
        for child in node:
            tag = _name(str(child.tag))
            if tag == "link":
                href = child.get("href")
                if href and child.get("rel", "alternate") == "alternate":
                    link = link or href
                elif child.text and not link:
                    link = child.text.strip()
            elif tag == "title" and not title:
                title = _plain("".join(child.itertext()))
            elif tag in ("description", "summary", "encoded", "content"):
                body = _plain("".join(child.itertext()))
                if len(body) > len(summary):
                    summary = body
            elif tag in ("pubdate", "published", "date", "updated") and child.text:
                dates[tag] = child.text.strip()
        # Ưu tiên ngày đăng lần đầu; "updated" chỉ dùng khi không còn ngày nào khác.
        published = next((dates[k] for k in ("pubdate", "published", "date", "updated")
                          if k in dates), None)
        if link and title:
            hits.append(Hit(link, title, summary[:4000], published))
    return hits
