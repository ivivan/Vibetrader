"""EDGAR complete-submission text → the readable parts of a filing (main document and EX-99 exhibits)."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

_DOCUMENT = re.compile(r"<DOCUMENT>(.*?)</DOCUMENT>", re.DOTALL)
_TYPE = re.compile(r"<TYPE>([^\n<]+)")
_TEXT = re.compile(r"<TEXT>(.*?)</TEXT>", re.DOTALL)
_SKIP = {"script", "style", "ix:header", "head"}
_BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
_CELL = {"td", "th"}


def split_submission(raw: str) -> list[tuple[str, str]]:
    """(document type, body) for each <DOCUMENT> block, in filing order."""
    out = []
    for block in _DOCUMENT.findall(raw):
        kind, text = _TYPE.search(block), _TEXT.search(block)
        if kind and text:
            out.append((kind.group(1).strip(), text.group(1).strip()))
    return out


def wanted(doc_type: str, form: str) -> bool:
    """The filing's own document (amended or not) and EX-99 exhibits (press releases, investor letters)."""
    base = form.removesuffix("/A")
    return doc_type.removesuffix("/A") == base or doc_type.upper().startswith("EX-99")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")
        elif tag in _CELL:
            self.parts.append(" | ")

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _tidy(text: str) -> str:
    lines = []
    for line in text.replace("\xa0", " ").splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        line = re.sub(r"^\|\s*", "", line)  # a row starts with a cell separator
        line = re.sub(r"(\s*\|\s*)+", " | ", line).strip(" |") if "|" in line else line
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def html_to_text(html: str) -> str:
    """Readable text: hidden XBRL header, scripts and styles dropped; blocks on new lines; cells joined by |."""
    if "<" not in html:
        return _tidy(unescape(html))
    parser = _Text()
    parser.feed(html)
    parser.close()
    return _tidy("".join(parser.parts))


_HEADER = re.compile(r"^=== (.+) ===$", re.MULTILINE)


def join_parts(parts: list[tuple[str, str]]) -> str:
    """Cache file layout: each part under a `=== <type> ===` line."""
    return "".join(f"=== {t} ===\n{text}\n\n" for t, text in parts)


def parts_in(cached: str) -> list[tuple[str, int]]:
    """(type, characters) per part of a cache file written by `join_parts`."""
    heads = list(_HEADER.finditer(cached))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(cached)
        out.append((m.group(1), len(cached[m.end() + 1 : end].rstrip("\n"))))
    return out
