"""Plain data types shared by every layer. No I/O, no UI."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    DEPOSIT = "DEPOSIT"
    WITHDRAW = "WITHDRAW"


@dataclass(frozen=True)
class Trade:
    date: datetime.date
    action: Action
    ticker: str | None
    shares: float | None
    price: float | None
    amount: float | None
    fees: float = 0.0
    strategy: str = ""
    account: str = ""
    note: str = ""
    row: int = 0  # 1-based data row in the source CSV (header excluded)


@dataclass(frozen=True)
class Split:
    ticker: str
    date: datetime.date
    ratio: float  # 4.0 means 1 share becomes 4


@dataclass(frozen=True)
class Holding:
    """One stock in holdings.csv (rows for the same ticker in several accounts merged)."""

    ticker: str
    shares: float
    avg_cost: float  # per share, fees included (as the broker shows it)
    sector: str
    accounts: tuple[str, ...]
    updated: datetime.date | None  # when the owner last changed the row: later splits are applied
    note: str = ""


@dataclass
class Position:
    ticker: str
    shares: float
    avg_cost: float
    realized_pnl: float
    strategies: tuple[str, ...]


@dataclass(frozen=True)
class EarningsEvent:
    ticker: str
    when: datetime.datetime  # timezone-aware, America/New_York
    eps_estimate: float | None
    eps_reported: float | None
    surprise_pct: float | None


@dataclass(frozen=True)
class Filing:
    ticker: str
    cik: int
    accession: str
    form: str
    filed: datetime.date
    report_date: datetime.date | None
    items: str
    description: str
    url: str


@dataclass(frozen=True)
class HolderFiling:
    """One Schedule 13D/13G (a holder of more than 5%, or leaving that level), read from its XML."""

    ticker: str
    accession: str
    form: str  # e.g. "SCHEDULE 13G/A"
    filed: datetime.date
    event_date: datetime.date | None
    filer: str  # the reporting person with the largest percent (a group's total)
    shares: float | None
    percent: float | None  # 3.8 means 3.8%
    parsed: bool  # False: the document could not be read (old text format, broken XML)
    url: str = ""
    issuer_cik: int | None = None  # the company the filing is about (from the XML)
    other_issuer: bool = False  # about another company (e.g. the stock's own fund), listed under our CIK


@dataclass(frozen=True)
class InstitutionHolder:
    """One of Yahoo's top institutional holders (from their quarterly 13F)."""

    name: str
    reported: datetime.date | None
    pct_held: float | None  # 0.0895 = 8.95% of the shares
    shares: float | None
    pct_change: float | None  # change in its shares since the previous quarter: 0.0478 = +4.78%


@dataclass(frozen=True)
class InstitutionSnapshot:
    """Yahoo's institutional ownership of one stock, as fetched on `date`."""

    ticker: str
    date: datetime.date
    inst_pct: float | None  # share of the stock held by institutions (0.81 = 81%)
    inst_count: int | None
    holders: tuple[InstitutionHolder, ...] = ()


@dataclass(frozen=True)
class HolderRow:
    """One 13D/13G with its comparison to the same holder's previous filing (for the 机构持仓 tab)."""

    filing: HolderFiling
    previous: float | None  # the same holder's previous percent; None: first in the record or unknown
    event: str | None  # "below5" | "activist" | "cut" | None
    change: str  # Chinese cell, e.g. "降到 5% 以下", "9.1% → 7.6%", "首次申报", "无法读取"


@dataclass(frozen=True)
class HolderAlert:
    """A big-holder event for 今天要看的; `accession` tells whether it is new since the previous update."""

    accession: str
    text: str
    filed: datetime.date | None = None  # SEC filing date: only recent filings count as news


@dataclass(frozen=True)
class HoldersView:
    ticker: str
    rows: list[HolderRow]  # newest first
    institutions: InstitutionSnapshot | None


@dataclass(frozen=True)
class OrderLevel:
    """A reference price for a limit order, with how often such an order filled over the past year."""

    price: float
    sources: tuple[str, ...]  # e.g. ("20 日最低", "基准区间上沿")
    distance: float  # signed fraction from the close: -0.042 = 4.2% below
    fill_1d: float | None  # share of past days the next day's low (buy) / high (sell) reached it
    fill_5d: float | None  # the same within the next 5 trading days


@dataclass(frozen=True)
class OrderLevelsView:
    ticker: str
    side: str  # "buy" | "sell"
    close: float | None
    date: datetime.date | None
    levels: list[OrderLevel]
    earnings_note: str | None
    reason: str | None  # why there is no table (no prices)


@dataclass(frozen=True)
class InsiderTrade:
    """One non-derivative transaction from an SEC Form 4."""

    ticker: str
    accession: str
    line: int  # order inside the filing
    filed: datetime.date
    trade_date: datetime.date
    owner: str
    role: str  # the filing's own words, e.g. "CEO", "Director"
    code: str  # transaction code: S open-market sale, P purchase, M option exercise, F tax withholding, G gift …
    shares: float
    price: float | None
    planned: bool | None  # the 10b5-1 box (aff10b5One); None when the filing does not have it


@dataclass(frozen=True)
class Fact:
    """One reported number from SEC XBRL company facts (latest value of an item)."""

    ticker: str
    cik: int
    item: str  # shares_outstanding, diluted_shares, cash, short_term_investments, debt, ...
    value: float
    period_end: datetime.date
    form: str
    accession: str
    filed: datetime.date
    tag: str  # XBRL tag(s) the value came from, so a wrong pick is visible
    period_start: datetime.date | None = None  # durations (revenue, weighted shares)


@dataclass(frozen=True)
class Sentiment:
    """One day's crowd snapshot of a stock (Yahoo): analyst targets, estimate revisions, short interest."""

    ticker: str
    date: datetime.date
    target_mean: float | None
    target_high: float | None
    target_low: float | None
    analysts: int | None
    short_pct: float | None  # short interest as a share of the float, e.g. 0.052
    short_date: datetime.date | None  # the exchange's short-interest date
    revisions_up: int | None  # next fiscal year's estimate raised, last 30 days
    revisions_down: int | None
    eps_now: float | None = None  # next fiscal year's average EPS estimate, today
    eps_30d: float | None = None  # the same average 30 days ago


@dataclass(frozen=True)
class LeadDoc:
    """A Federal Register document matched by a red line's `leads` search."""

    number: str  # Federal Register document number, e.g. 2026-25001
    date: datetime.date  # publication date
    type: str  # Rule, Proposed Rule, Notice, Presidential Document, ...
    agencies: str  # names joined by "、"
    title: str
    abstract: str | None
    url: str
    found: datetime.date | None = None  # the update that first fetched it


class LedgerError(Exception):
    def __init__(self, row: int | None, message: str):
        self.row = row
        self.message = message
        super().__init__(f"row {row}: {message}" if row is not None else message)


@dataclass(frozen=True)
class LineState:
    group: str  # "overheat" | "thesis_broken"
    text: str
    state: str  # "ok" | "near" | "hit" | "unknown"
    review_due: bool = False
    new_leads: int = 0


@dataclass(frozen=True)
class StockState:
    """What the app said about one stock on one market day (one row of focus_snapshots)."""

    ticker: str
    held: bool
    close: float | None
    band: str | None
    weighted: float | None
    review: str
    move: str
    lines: tuple[LineState, ...] | None  # () no red-lines file, None unusable file
    holder_alerts: tuple[HolderAlert, ...] | None = None  # None: saved before 机构持仓 existed (or not known)
