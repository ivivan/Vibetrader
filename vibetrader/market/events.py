"""Company events: earnings dates (Yahoo via yfinance) and SEC filings (EDGAR submissions API, free/official)."""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from datetime import time as dtime
from typing import Protocol

import pandas as pd

from vibetrader.market.facts import parse_company_facts
from vibetrader.models import EarningsEvent, Fact, Filing

BASE_FORMS = {"10-K", "10-Q", "8-K", "4", "SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G"}
FORMS = BASE_FORMS | {f + "/A" for f in BASE_FORMS}

_FORM_NAMES = {
    "10-K": "Annual report",
    "10-Q": "Quarterly report",
    "8-K": "Current report",
    "4": "Insider transaction (Form 4)",
    "SC 13D": "Activist stake >5% (13D)",
    "SCHEDULE 13D": "Activist stake >5% (13D)",
    "SC 13G": "Passive stake >5% (13G)",
    "SCHEDULE 13G": "Passive stake >5% (13G)",
}

_8K_ITEMS = {
    "1.01": "Material agreement",
    "1.02": "Agreement terminated",
    "1.03": "Bankruptcy",
    "1.05": "Cybersecurity incident",
    "2.01": "Acquisition or disposal",
    "2.02": "Results of operations",
    "2.03": "New debt obligation",
    "2.05": "Restructuring costs",
    "2.06": "Impairment",
    "3.01": "Delisting notice",
    "3.02": "Unregistered share sale",
    "3.03": "Change to shareholder rights",
    "4.01": "Auditor change",
    "4.02": "Prior financials unreliable",
    "5.01": "Change of control",
    "5.02": "Officer or director change",
    "5.03": "Bylaws or fiscal year change",
    "5.07": "Shareholder vote results",
    "7.01": "Regulation FD disclosure",
    "8.01": "Other events",
    "9.01": "Exhibits",
}

_OPEN, _CLOSE = dtime(9, 30), dtime(16, 0)


def _num(v) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def parse_earnings(ticker: str, df: pd.DataFrame | None) -> list[EarningsEvent]:
    if df is None or df.empty:
        return []
    return [
        EarningsEvent(
            ticker,
            ts.to_pydatetime(),
            _num(row.get("EPS Estimate")),
            _num(row.get("Reported EPS")),
            _num(row.get("Surprise(%)")),
        )
        for ts, row in df.iterrows()
    ]


def earnings_timing(when: datetime) -> str:
    t = when.time()
    if t == dtime(0, 0):  # Yahoo gives midnight when the company has not announced the time
        return "time not announced"
    if t < _OPEN:
        return "before open"
    if t >= _CLOSE:
        return "after close"
    return "during market"


def _norm(ticker: str) -> str:
    return ticker.strip().upper().replace(".", "-")


def ticker_cik_map(company_tickers: dict) -> dict[str, int]:
    return {_norm(v["ticker"]): int(v["cik_str"]) for v in company_tickers.values()}


def describe_filing(form: str, items: str) -> str:
    amended = form.endswith("/A")
    base = form[:-2] if amended else form
    name = _FORM_NAMES.get(base, base)
    if base == "8-K" and items:
        parts = [f"{_8K_ITEMS[i]} ({i})" if i in _8K_ITEMS else f"Item {i}" for i in items.split(",") if i]
        name = f"{name}: {', '.join(parts)}"
    return f"{name} (amended)" if amended else name


def parse_submissions(ticker: str, cik: int, submissions: dict, since: date) -> list[Filing]:
    r = submissions["filings"]["recent"]
    out = []
    for i, form in enumerate(r["form"]):
        filed = date.fromisoformat(r["filingDate"][i])
        if form not in FORMS or filed < since:
            continue
        acc = r["accessionNumber"][i]
        report = r.get("reportDate", [""] * len(r["form"]))[i]
        items = r.get("items", [""] * len(r["form"]))[i] or ""
        out.append(
            Filing(
                ticker=ticker,
                cik=cik,
                accession=acc,
                form=form,
                filed=filed,
                report_date=date.fromisoformat(report) if report else None,
                items=items,
                description=describe_filing(form, items),
                url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{r['primaryDocument'][i]}",
            )
        )
    return out


# --- providers ----------------------------------------------------------------------------------------------


class EarningsProvider(Protocol):
    def earnings(self, ticker: str) -> list[EarningsEvent]: ...


class FilingsProvider(Protocol):
    def filings(self, ticker: str, since: date) -> list[Filing]: ...

    def company_facts(self, ticker: str) -> list[Fact]: ...

    def submission_text(self, cik: int, accession: str) -> str: ...

    def insider_xml(self, url: str) -> str: ...


class NotAFiler(LookupError):
    """Ticker has no SEC filings of its own (fund, foreign issuer, typo)."""


class YahooEarnings:
    def earnings(self, ticker: str) -> list[EarningsEvent]:
        import yfinance as yf

        return parse_earnings(ticker, yf.Ticker(ticker).get_earnings_dates(limit=12))


class SecFilings:
    """EDGAR submissions API. `contact` ("Name email") is required by SEC in the User-Agent."""

    TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
    SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
    FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

    def __init__(self, contact: str, pause: float = 0.15):
        self.user_agent = f"Vibetrader personal research {contact}"
        self.pause = pause  # SEC fair use: at most 10 requests/second
        self._ciks: dict[str, int] | None = None
        self._map_error: Exception | None = None

    ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accession}.txt"

    def _fetch(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        finally:
            time.sleep(self.pause)  # pace failures too, or a refusal turns into a burst of retries

    def _get(self, url: str) -> dict:
        return json.loads(self._fetch(url))

    def _cik(self, ticker: str) -> int:
        if self._map_error is not None:  # ticker map failed earlier in this run: don't hammer SEC
            raise self._map_error
        if self._ciks is None:
            try:
                self._ciks = ticker_cik_map(self._get(self.TICKERS_URL))
            except Exception as e:
                self._map_error = e
                raise
        cik = self._ciks.get(_norm(ticker))
        if cik is None:
            raise NotAFiler(f"{ticker} is not an SEC filer (fund, foreign issuer or unknown ticker)")
        return cik

    def filings(self, ticker: str, since: date) -> list[Filing]:
        cik = self._cik(ticker)
        return parse_submissions(ticker, cik, self._get(self.SUBMISSIONS_URL.format(cik=cik)), since)

    def company_facts(self, ticker: str) -> list[Fact]:
        cik = self._cik(ticker)
        try:
            doc = self._get(self.FACTS_URL.format(cik=cik))
        except urllib.error.HTTPError as e:
            if e.code == 404:  # filer without XBRL financial data
                return []
            raise
        return parse_company_facts(ticker, doc)

    def submission_text(self, cik: int, accession: str) -> str:
        """The filing's complete submission text (every document, SGML-wrapped)."""
        url = self.ARCHIVE_URL.format(cik=cik, folder=accession.replace("-", ""), accession=accession)
        return self._fetch(url).decode("utf-8", errors="replace")

    def insider_xml(self, url: str) -> str:
        """A Form 4's raw XML (`url` already without the stylesheet folder)."""
        return self._fetch(url).decode("utf-8", errors="replace")


class FakeEvents:
    """In-memory earnings + filings provider for tests."""

    def __init__(
        self,
        earnings: dict[str, list[EarningsEvent]] | None = None,
        filings: dict[str, list[Filing]] | None = None,
        fail: set[str] = frozenset(),
        facts: dict[str, list[Fact]] | None = None,
        documents: dict[str, str] | None = None,
        insider: dict[str, str] | None = None,
    ):
        self._insider = insider or {}
        self.insider_calls = 0
        self._documents = documents or {}
        self.documents_calls = 0
        self._earnings = earnings or {}
        self._filings = filings or {}
        self._facts = facts or {}
        self.fail = set(fail)
        self.facts_calls = 0

    def earnings(self, ticker: str) -> list[EarningsEvent]:
        if ticker in self.fail:
            raise RuntimeError(f"earnings failed for {ticker}")
        return list(self._earnings.get(ticker, []))

    def filings(self, ticker: str, since: date) -> list[Filing]:
        if ticker in self.fail:
            raise RuntimeError(f"filings failed for {ticker}")
        if ticker not in self._filings:
            raise NotAFiler(f"{ticker} is not an SEC filer (fund, foreign issuer or unknown ticker)")
        return [f for f in self._filings[ticker] if f.filed >= since]

    def company_facts(self, ticker: str) -> list[Fact]:
        self.facts_calls += 1
        if ticker in self.fail:
            raise RuntimeError(f"facts failed for {ticker}")
        if ticker not in self._facts:
            raise NotAFiler(f"{ticker} is not an SEC filer (fund, foreign issuer or unknown ticker)")
        return list(self._facts[ticker])

    def submission_text(self, cik: int, accession: str) -> str:
        self.documents_calls += 1
        return self._documents[accession]

    def insider_xml(self, url: str) -> str:
        self.insider_calls += 1
        if url not in self._insider:
            raise RuntimeError(f"no Form 4 at {url}")
        return self._insider[url]
