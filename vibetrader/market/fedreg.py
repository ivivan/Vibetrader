"""Federal Register search for red-line leads (design: docs/superpowers/specs/2026-12-18-federal-register-leads-design.md).

Only search terms and agency slugs are sent; no key. Parsing is pure and tested; `FederalRegister` holds the network calls.
"""

from __future__ import annotations

import json
import urllib.request
from datetime import date
from typing import Protocol
from urllib.parse import urlencode

from vibetrader.models import LeadDoc
from vibetrader.redlines.params import LeadSearch

API = "https://www.federalregister.gov/api/v1/documents.json"
FIELDS = ("document_number", "title", "type", "publication_date", "html_url", "abstract", "agencies")
PER_PAGE = 100
MAX_PAGES = 5


def search_url(term: str, agencies: tuple[str, ...], since: date, page: int = 1) -> str:
    """Newest first; a term with a space is sent as a quoted phrase so both words must appear together."""
    phrase = f'"{term}"' if " " in term else term
    params: list[tuple[str, str]] = [
        ("conditions[term]", phrase),
        *(("conditions[agencies][]", a) for a in agencies),
        ("conditions[publication_date][gte]", since.isoformat()),
        ("order", "newest"),
        ("per_page", str(PER_PAGE)),
        ("page", str(page)),
        *(("fields[]", f) for f in FIELDS),
    ]
    return f"{API}?{urlencode(params)}"


def parse_documents(doc: dict) -> list[LeadDoc]:
    """Results with a number and a valid publication date; agency names joined by "、"."""
    out = []
    for r in doc.get("results") or []:
        number = str(r.get("document_number") or "").strip()
        try:
            day = date.fromisoformat(str(r.get("publication_date")))
        except ValueError:
            continue
        if not number:
            continue
        names = [str(a.get("name") or a.get("raw_name") or "") for a in r.get("agencies") or []]
        out.append(
            LeadDoc(
                number=number,
                date=day,
                type=str(r.get("type") or ""),
                agencies="、".join(n for n in names if n),
                title=str(r.get("title") or "").strip(),
                abstract=r.get("abstract") or None,
                url=str(r.get("html_url") or f"https://www.federalregister.gov/d/{number}"),
            )
        )
    return out


def _merge(docs: list[LeadDoc]) -> list[LeadDoc]:
    """One per document number, newest first."""
    seen: dict[str, LeadDoc] = {}
    for d in docs:
        seen.setdefault(d.number, d)
    return sorted(seen.values(), key=lambda d: (d.date, d.number), reverse=True)


class LeadsProvider(Protocol):
    def search(self, s: LeadSearch, since: date) -> list[LeadDoc]: ...


class FederalRegister:
    def _get(self, url: str) -> dict:
        req = urllib.request.Request(url, headers={"User-Agent": "Vibetrader personal research"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    def search(self, s: LeadSearch, since: date) -> list[LeadDoc]:
        docs: list[LeadDoc] = []
        for term in s.terms:
            for page in range(1, MAX_PAGES + 1):
                body = self._get(search_url(term, s.agencies, since, page))
                docs += parse_documents(body)
                if not body.get("next_page_url"):
                    break
        return _merge(docs)


class FakeLeads:
    """In-memory provider for tests: documents keyed by a search's terms; a term in `fail` raises."""

    def __init__(
        self, docs: dict[tuple[str, ...], list[LeadDoc]] | None = None, fail: set[str] = frozenset()
    ):
        self._docs = docs or {}
        self.fail = set(fail)

    def search(self, s: LeadSearch, since: date) -> list[LeadDoc]:
        if self.fail & set(s.terms):
            raise RuntimeError(f"leads failed for {s.terms}")
        return _merge([d for d in self._docs.get(s.terms, []) if d.date >= since])
