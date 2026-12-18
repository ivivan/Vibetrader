"""Holders of a company: SEC Schedule 13D/13G (more than 5%) parsed from XML. Network access lives in events.SecFilings."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET  # SEC EDGAR is the only source; expat limits entity expansion
from datetime import date, datetime
from typing import Protocol

import pandas as pd

from vibetrader.models import HolderFiling, InstitutionHolder, InstitutionSnapshot

_BASE = ("SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G")
HOLDER_FORMS = frozenset([*_BASE, *(f"{f}/A" for f in _BASE)])

_STYLESHEET = re.compile(r"/xsl[^/]+/")
_NAME = "reportingPersonName"
_SHARES = ("reportingPersonBeneficiallyOwnedAggregateNumberOfShares", "aggregateAmountOwned")
_PERCENT = ("classPercent", "percentOfClass")
_EVENT = ("eventDateRequiresFilingThisStatement", "dateOfEvent")
_ISSUER = ("issuerCik", "issuerCIK")
_SUFFIXES = re.compile(r"[^\w]+")


def raw_xml_url(url: str) -> str:
    """EDGAR's index points at an HTML rendering (…/xslSCHEDULE_13G_X02/primary_doc.xml); the raw XML drops that folder."""
    return _STYLESHEET.sub("/", url)


def normalize_name(name: str) -> str:
    """For matching one holder across filings: case and punctuation ignored."""
    return " ".join(_SUFFIXES.sub(" ", name.upper()).split())


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(node: ET.Element, names: tuple[str, ...] | str) -> str:
    names = (names,) if isinstance(names, str) else names
    for c in node:
        if _local(c.tag) in names:
            return (c.text or "").strip()
    return ""


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", "")) if text else None
    except ValueError:
        return None


def _date(text: str) -> date | None:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def parse_schedule13(ticker: str, accession: str, form: str, filed: date, xml: str) -> HolderFiling:
    """The cover page's reporting persons → the one with the largest percent (a group's total; ties → first)."""
    unread = HolderFiling(ticker, accession, form, filed, None, "", None, None, False)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return unread
    event = issuer = None
    people = []
    for node in root.iter():
        if issuer is None and _local(node.tag) in _ISSUER:
            n = _number((node.text or "").strip())
            issuer = None if n is None else int(n)
        if event is None and _local(node.tag) in _EVENT:
            event = _date((node.text or "").strip())
        kids = {_local(c.tag) for c in node}
        # A cover-page block has the name and the percent side by side; later repeats (Item 4, signatures) don't.
        if _NAME in kids and kids & set(_PERCENT):
            people.append(
                (_child(node, _NAME), _number(_child(node, _SHARES)), _number(_child(node, _PERCENT)))
            )
    if not people:
        return unread
    best = people[0]
    for p in people[1:]:
        if p[2] is not None and (best[2] is None or p[2] > best[2]):
            best = p
    name, shares, percent = best
    return HolderFiling(ticker, accession, form, filed, event, name, shares, percent, True, issuer_cik=issuer)


# --- Yahoo institutional holders --------------------------------------------------------------------------------
def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _day(v) -> date | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    try:
        ts = pd.Timestamp(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(ts) else ts.date()


def parse_yahoo_holders(
    ticker: str, day: date, major: pd.DataFrame | None, holders: pd.DataFrame | None
) -> InstitutionSnapshot:
    """yfinance's `major_holders` (Breakdown → Value) and `institutional_holders` (top 10) → one snapshot."""
    pct = count = None
    if major is not None and not major.empty and "Value" in major.columns:
        values = major["Value"]
        pct = _num(values.get("institutionsPercentHeld"))
        n = _num(values.get("institutionsCount"))
        count = None if n is None else int(n)
    rows: list[InstitutionHolder] = []
    if holders is not None and not holders.empty and "Holder" in holders.columns:
        for r in holders.to_dict("records"):
            rows.append(
                InstitutionHolder(
                    str(r.get("Holder", "")).strip(),
                    _day(r.get("Date Reported")),
                    _num(r.get("pctHeld")),
                    _num(r.get("Shares")),
                    _num(r.get("pctChange")),
                )
            )
    return InstitutionSnapshot(ticker, day, pct, count, tuple(rows))


class InstitutionsProvider(Protocol):
    def fetch(self, ticker: str, day: date) -> InstitutionSnapshot: ...


class YahooInstitutions:
    def fetch(self, ticker: str, day: date) -> InstitutionSnapshot:
        import yfinance as yf

        t = yf.Ticker(ticker)  # only the ticker symbol is sent
        return parse_yahoo_holders(ticker, day, t.major_holders, t.institutional_holders)


class FakeInstitutions:
    """In-memory institutions provider for tests."""

    def __init__(self, snapshots: dict[str, InstitutionSnapshot] | None = None, fail: set[str] = frozenset()):
        self._snapshots = snapshots or {}
        self.fail = set(fail)
        self.calls = 0

    def fetch(self, ticker: str, day: date) -> InstitutionSnapshot:
        self.calls += 1
        if ticker in self.fail:
            raise RuntimeError(f"institutions failed for {ticker}")
        s = self._snapshots.get(ticker)
        return InstitutionSnapshot(ticker, day, None, None) if s is None else s
