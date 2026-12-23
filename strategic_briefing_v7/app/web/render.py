"""Markdown sang HTML an toàn: tắt HTML thô, lọc bằng nh3, thêm mục lục và khung cuộn cho bảng."""

from __future__ import annotations

import html
import re
from pathlib import Path

import nh3
from markdown_it import MarkdownIt

_MD = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "li", "strong", "em", "blockquote", "code", "pre", "table", "thead", "tbody", "tr", "th", "td", "a", "br", "hr"}
STATIC = Path(__file__).parent / "static"


def to_html(md: str) -> str:
    return nh3.clean(_MD.render(md), tags=_TAGS, attributes={"a": {"href", "title"}}, url_schemes={"https", "http"}, link_rel="noopener noreferrer nofollow")


def report_body(md: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Trả về (HTML, mục lục [(cấp, id, tiêu đề)])."""
    lines = md.split("\n", 2)
    title, sub = (lines + ["", "", ""])[:2]
    rest = lines[2] if len(lines) > 2 else ""
    body = to_html(rest)
    toc: list[tuple[int, str, str]] = []

    def head(m: re.Match[str]) -> str:
        level, inner = int(m.group(1)), m.group(2)
        anchor = f"muc-{len(toc) + 1}"
        toc.append((level, anchor, html.unescape(re.sub(r"<[^>]+>", "", inner))))
        return f'<h{level} id="{anchor}">{inner}</h{level}>'

    body = re.sub(r"<h([1-3])>(.*?)</h\1>", head, body, flags=re.S)
    body = body.replace("<table>", '<div class="scroll"><table>').replace("</table>", "</table></div>")
    body = re.sub(r'<a href="([^"]+)"([^>]*)>(S\d{3,4})</a>', r'<a class="cite" data-source="\3" href="\1" target="_blank"\2>\3</a>', body)
    return f'<h1 class="title">{html.escape(title)}</h1><p class="subtitle">{html.escape(sub)}</p>{body}', toc


def toc_html(toc: list[tuple[int, str, str]], href: str = "") -> str:
    return "<ol>" + "".join(f'<li class="l{lv}"><a href="{href}#{i}">{html.escape(t)}</a></li>' for lv, i, t in toc if lv <= 2) + "</ol>"


def render_report(md: str, standalone: bool = False) -> str:
    body, toc = report_body(md)
    if not standalone:
        return body
    css = (STATIC / "style.css").read_text("utf-8")
    return (
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{html.escape(md.split(chr(10), 1)[0])}</title><style>{css}</style></head><body><main class="reader">'
        f'<nav class="toc">{toc_html(toc)}</nav><article class="report">{body}</article></main></body></html>'
    )
