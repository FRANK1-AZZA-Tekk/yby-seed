"""Extração HTML → Markdown (trafilatura com fallback stdlib)."""

from __future__ import annotations

import re
from html.parser import HTMLParser


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        elif tag in {"p", "br", "div", "h1", "h2", "h3", "h4", "li", "tr"}:
            self._chunks.append("\n")
        elif tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._chunks.append(f"[{href}](")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        elif tag == "a":
            self._chunks.append(")")
        elif tag in {"p", "div", "li", "h1", "h2", "h3", "h4"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = data.strip()
        if text:
            self._chunks.append(text + " ")

    def text(self) -> str:
        raw = "".join(self._chunks)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def _fallback_html_to_markdown(html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(html or "")
    parser.close()
    return parser.text()


def html_to_markdown(html: str, *, url: str | None = None) -> str:
    """Extrai texto limpo; preferir trafilatura quando instalado."""

    if not html or not html.strip():
        return ""
    try:
        import trafilatura
    except ImportError:
        return _fallback_html_to_markdown(html)

    extracted = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
        favor_recall=True,
    )
    if extracted and extracted.strip():
        return extracted.strip()
    return _fallback_html_to_markdown(html)


__all__ = ["html_to_markdown"]
