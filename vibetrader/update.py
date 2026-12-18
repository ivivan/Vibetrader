"""Fetch the latest daily prices into the local store. Run: python -m vibetrader.update"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from vibetrader.analysis.snapshot import market_days
from vibetrader.config import (
    BENCHMARKS,
    HISTORY_DAYS,
    MARKET_SERIES,
    Settings,
    load_user_settings,
    sec_contact,
    sec_setup_problem,
)
from vibetrader.ledger.holdings import Book, account_value, adjust_holdings_for_splits
from vibetrader.market.events import (
    EarningsProvider,
    FilingsProvider,
    NotAFiler,
    SecFilings,
    YahooEarnings,
)
from vibetrader.market.facts import FACTS_VERSION
from vibetrader.market.fedreg import FederalRegister, LeadsProvider
from vibetrader.market.holders import (
    HOLDER_FORMS,
    InstitutionsProvider,
    YahooInstitutions,
    parse_schedule13,
    raw_xml_url,
)
from vibetrader.market.insider import parse_form4, raw_form4_url
from vibetrader.market.provider import PriceProvider
from vibetrader.market.sentiment import (
    LlamaSupply,
    SentimentProvider,
    SupplyProvider,
    YahooSentiment,
)
from vibetrader.models import Trade
from vibetrader.redlines.params import LeadSearch
from vibetrader.store.sqlite import PriceStore


@dataclass
class UpdateResult:
    ticker: str
    ok: bool
    rows: int
    message: str


@dataclass
class UpdateReport:
    results: list[UpdateResult]

    @property
    def failed(self) -> list[UpdateResult]:
        return [r for r in self.results if not r.ok]


def tickers_to_update(trades: list[Trade], watchlist: list[str], today: date) -> dict[str, date]:
    default = today - timedelta(days=HISTORY_DAYS)
    starts: dict[str, date] = {}
    for tr in trades:
        if tr.ticker:
            starts[tr.ticker] = min(starts.get(tr.ticker, default), tr.date)
    for t in watchlist:
        starts.setdefault(t, default)
    earliest = min([*starts.values(), default])
    for b in (*BENCHMARKS, *MARKET_SERIES):
        starts[b] = earliest
    return starts


def _update_one(
    provider: PriceProvider, store: PriceStore, ticker: str, start: date, today: date
) -> UpdateResult:
    known = set(store.get_splits(ticker))
    splits = provider.splits(ticker)
    new_splits = [s for s in splits if s not in known]
    first, last = store.first_date(ticker), store.last_date(ticker)

    if last is None or new_splits:
        # First download, or stored prices are on an old split basis: replace everything. Splits are
        # recorded in the same transaction, so a failed fetch leaves the split "new" for the next run.
        bars = provider.daily_bars(ticker, min(start, first or start), today)
        if bars.empty:
            raise ValueError(f"no data for {ticker}")
        rows = store.replace_history(ticker, bars, splits)
        return UpdateResult(ticker, True, rows, "split detected, full refetch" if last else f"{rows} rows")

    new_rows = 0
    if start < first:  # an older trade was added: backfill the gap
        new_rows += store.upsert_prices(ticker, provider.daily_bars(ticker, start, first - timedelta(days=1)))
    # Re-read the last stored day too, so a bar saved mid-session gets its final close.
    bars = provider.daily_bars(ticker, last, today)
    store.upsert_prices(ticker, bars)
    new_rows += int((bars["date"] > last).sum()) if not bars.empty else 0
    return UpdateResult(ticker, True, new_rows, f"{new_rows} new rows" if new_rows else "up to date")


def run_update(
    provider: PriceProvider, store: PriceStore, starts: dict[str, date], today: date, now: datetime
) -> UpdateReport:
    results = []
    for ticker, start in starts.items():
        try:
            res = _update_one(provider, store, ticker, start, today)
        except Exception as e:  # noqa: BLE001 - one bad ticker must not stop the rest
            res = UpdateResult(ticker, False, 0, f"{type(e).__name__}: {e}")
        store.log_fetch(ticker, res.ok, res.message, now)
        results.append(res)
    return UpdateReport(results)


SEC_SETUP_MESSAGE = (
    'skipped: add your contact to data/settings.toml as  [sec] contact = "Name email"  '
    "(SEC requires it; see examples/settings.toml)"
)
FILINGS_LOOKBACK_DAYS = 365


def _record(store: PriceStore, results: list[UpdateResult], res: UpdateResult, now: datetime) -> None:
    store.log_fetch(res.ticker, res.ok, res.message, now)
    results.append(res)


def run_events_update(
    earnings: EarningsProvider,
    filings: FilingsProvider | None,
    store: PriceStore,
    tickers: list[str],
    today: date,
    now: datetime,
    sec_problem: str | None = None,
) -> UpdateReport:
    """Earnings dates and SEC filings per ticker. Failures are reported per ticker and never stop the rest.

    `filings=None` means SEC is not configured; `sec_problem` says why (shown on Data status).
    """
    results: list[UpdateResult] = []
    since = today - timedelta(days=FILINGS_LOOKBACK_DAYS)
    for t in tickers:
        name = f"{t} earnings"
        try:
            events = earnings.earnings(t)
            if events:  # an empty answer may be a Yahoo glitch: keep what we know
                store.replace_earnings(t, events)
            res = UpdateResult(
                name, True, len(events), f"{len(events)} dates" if events else "no earnings dates"
            )
        except Exception as e:  # noqa: BLE001 - one bad ticker must not stop the rest
            res = UpdateResult(name, False, 0, f"{type(e).__name__}: {e}")
        _record(store, results, res, now)

        if filings is None:
            continue
        name = f"{t} filings"
        try:
            found = filings.filings(t, since)
            store.upsert_filings(found)
            res = UpdateResult(name, True, len(found), f"{len(found)} filings in the last year")
        except NotAFiler as e:
            res = UpdateResult(name, True, 0, str(e))
        except Exception as e:  # noqa: BLE001
            res = UpdateResult(name, False, 0, f"{type(e).__name__}: {e}")
        _record(store, results, res, now)

    if filings is None:
        msg = f"{SEC_SETUP_MESSAGE} [{sec_problem}]" if sec_problem else SEC_SETUP_MESSAGE
        _record(store, results, UpdateResult("SEC filings", False, 0, msg), now)
    else:  # replaces an earlier "not configured" row on Data status
        _record(store, results, UpdateResult("SEC filings", True, 0, "contact configured"), now)
    return UpdateReport(results)


FACTS_REFRESH_DAYS = 30
PERIODIC_FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A"}


def _facts_due(store: PriceStore, ticker: str, now: datetime) -> bool:
    """Never fetched, a 10-Q/10-K since the last fetch, a month old, or stored by an older parser version."""
    last = store.last_ok_fetch(f"{ticker} facts")
    if last is None or now - last > timedelta(days=FACTS_REFRESH_DAYS):
        return True
    stored = store.get_facts(ticker)
    version = next((f.value for f in stored if f.item == "facts_version"), 0)
    if stored and version < FACTS_VERSION:
        return True  # written by an older parser: refetch once for the items added since
    filings = store.get_filings([ticker])
    periodic = filings[filings["form"].isin(PERIODIC_FORMS)] if not filings.empty else filings
    return not periodic.empty and max(periodic["filed"]) >= last.date()


def run_facts_update(
    provider: FilingsProvider | None, store: PriceStore, tickers: list[str], now: datetime
) -> UpdateReport:
    """SEC company facts for stocks with a valuation file. Runs after filings, so new 10-Qs are known.

    `provider=None` (SEC not configured) → nothing; the "SEC filings" setup row already explains why.
    """
    results: list[UpdateResult] = []
    if provider is None:
        return UpdateReport(results)
    for t in tickers:
        if not _facts_due(store, t, now):
            continue
        name = f"{t} facts"
        try:
            facts = provider.company_facts(t)
            store.replace_facts(t, facts)
            if facts:
                latest = max(f.period_end for f in facts)
                res = UpdateResult(name, True, len(facts), f"{len(facts)} items, latest period {latest}")
            else:
                res = UpdateResult(name, True, 0, "no US-GAAP facts (foreign filer or no XBRL data)")
        except NotAFiler as e:
            res = UpdateResult(name, True, 0, str(e))
        except Exception as e:  # noqa: BLE001 - one bad ticker must not stop the rest
            res = UpdateResult(name, False, 0, f"{type(e).__name__}: {e}")
        _record(store, results, res, now)
    return UpdateReport(results)


INSIDER_LOOKBACK_DAYS = 90
INSIDER_FORMS = ("4", "4/A")


def run_insider_update(
    filings: FilingsProvider | None, store: PriceStore, tickers: list[str], today: date, now: datetime
) -> UpdateReport:
    """Form 4 filings from the last 90 days not parsed yet: downloaded once, parsed, stored. Runs after filings.

    One bad filing is reported in the ticker's row; it stays unparsed, so the next run tries it again.
    """
    results: list[UpdateResult] = []
    if filings is None:
        return UpdateReport(results)
    since = today - timedelta(days=INSIDER_LOOKBACK_DAYS)
    for t in tickers:
        known = store.parsed_insider(t)
        rows = store.get_filings([t], since=since)
        todo = rows[rows["form"].isin(INSIDER_FORMS) & ~rows["accession"].isin(known)]
        done, trades, errors = 0, 0, []
        for f in todo.itertuples():
            try:
                found = parse_form4(t, f.accession, f.filed, filings.insider_xml(raw_form4_url(f.url)))
            except Exception as e:  # noqa: BLE001 - one bad filing must not stop the rest
                errors.append(f"{f.accession}: {type(e).__name__}: {e}")
                continue
            store.save_insider(f.accession, t, found, now)
            done, trades = done + 1, trades + len(found)
        message = f"{done} new filings, {trades} trades"
        if errors:
            message += f"; {len(errors)} failed ({errors[0]})"
        _record(store, results, UpdateResult(f"{t} insider", not errors, trades, message), now)
    return UpdateReport(results)


def run_holders_update(
    filings: FilingsProvider | None, store: PriceStore, tickers: list[str], now: datetime
) -> UpdateReport:
    """Every stored 13D/13G not read yet: downloaded once, parsed, stored (unreadable ones too). Runs after filings.

    A download that fails is reported in the ticker's row and tried again next run.
    """
    results: list[UpdateResult] = []
    if filings is None:
        return UpdateReport(results)
    for t in tickers:
        known = store.parsed_holder_accessions(t)
        rows = store.get_filings([t])
        todo = rows[rows["form"].isin(HOLDER_FORMS) & ~rows["accession"].isin(known)]
        done, errors = 0, []
        for f in todo.itertuples():
            try:
                xml = filings.insider_xml(raw_xml_url(f.url))  # any EDGAR XML, not only Form 4
            except Exception as e:  # noqa: BLE001 - one bad filing must not stop the rest
                errors.append(f"{f.accession}: {type(e).__name__}: {e}")
                continue
            parsed = parse_schedule13(t, f.accession, f.form, f.filed, xml)
            other = parsed.issuer_cik is not None and parsed.issuer_cik != int(f.cik)
            store.save_holder_filing(replace(parsed, url=f.url, other_issuer=other), now)
            done += 1
        message = f"{done} new filings"
        if errors:
            message += f"; {len(errors)} failed ({errors[0]})"
        _record(store, results, UpdateResult(f"{t} holders", not errors, done, message), now)
    return UpdateReport(results)


INSTITUTIONS_EVERY_DAYS = 7  # Yahoo's figures change once a quarter


def run_institutions_update(
    provider: InstitutionsProvider | None, store: PriceStore, tickers: list[str], today: date, now: datetime
) -> UpdateReport:
    """Yahoo's institutional holders for each red-lined stock, at most once a week; a failure is logged, never raised."""
    results: list[UpdateResult] = []
    if provider is None:
        return UpdateReport(results)
    for t in tickers:
        last = store.latest_institutions(t)
        if last is not None and (today - last.date).days < INSTITUTIONS_EVERY_DAYS:
            continue
        try:
            s = provider.fetch(t, today)
        except Exception as e:  # noqa: BLE001 - one stock must not stop the rest
            _record(
                store, results, UpdateResult(f"{t} institutions", False, 0, f"{type(e).__name__}: {e}"), now
            )
            continue
        store.save_institutions(s)
        message = f"{len(s.holders)} holders" if s.holders else "no institutional data"
        _record(store, results, UpdateResult(f"{t} institutions", True, len(s.holders), message), now)
    return UpdateReport(results)


def default_institutions_provider() -> InstitutionsProvider:
    return YahooInstitutions()


def run_sentiment_update(
    provider: SentimentProvider | None, store: PriceStore, tickers: list[str], today: date, now: datetime
) -> UpdateReport:
    """Today's crowd snapshot (Yahoo) for each red-lined stock; a failure is logged, never raised."""
    results: list[UpdateResult] = []
    if provider is None:
        return UpdateReport(results)
    for t in tickers:
        try:
            s = provider.snapshot(t, today)
        except Exception as e:  # noqa: BLE001 - one stock must not stop the rest
            _record(store, results, UpdateResult(f"{t} sentiment", False, 0, f"{type(e).__name__}: {e}"), now)
            continue
        store.save_sentiment(s)
        _record(store, results, UpdateResult(f"{t} sentiment", True, 1, f"{s.analysts or 0} analysts"), now)
    return UpdateReport(results)


def run_supply_update(
    provider: SupplyProvider | None, store: PriceStore, coins: list[str], now: datetime
) -> UpdateReport:
    """Daily circulating supply (DefiLlama) of each stablecoin a red line names; stored as "<COIN> supply"."""
    results: list[UpdateResult] = []
    if provider is None:
        return UpdateReport(results)
    for coin in coins:
        name = f"{coin} supply"
        try:
            points = provider.history(coin)
        except Exception as e:  # noqa: BLE001
            _record(store, results, UpdateResult(name, False, 0, f"{type(e).__name__}: {e}"), now)
            continue
        store.save_series(name, points)
        _record(store, results, UpdateResult(name, bool(points), len(points), f"{len(points)} days"), now)
    return UpdateReport(results)


LEADS_LOOKBACK_DAYS = 90  # a search's first fetch
LEADS_OVERLAP_DAYS = 7  # later fetches re-read a week, for documents indexed late


def run_leads_update(
    provider: LeadsProvider | None,
    store: PriceStore,
    searches: list[tuple[str, str, LeadSearch]],
    today: date,
    now: datetime,
) -> UpdateReport:
    """Federal Register documents for each red line's `leads` searches; one fetch-log row per stock "<T> leads".
    A failure is logged, never raised, and keeps what is stored."""
    results: list[UpdateResult] = []
    if provider is None:
        return UpdateReport(results)
    by_ticker: dict[str, list[tuple[str, LeadSearch]]] = {}
    for tk, line, s in searches:
        by_ticker.setdefault(tk, []).append((line, s))
    for tk, items in by_ticker.items():
        found, errors = 0, []
        for line, s in items:
            latest = store.latest_lead_date(tk, line)
            since = (
                today - timedelta(days=LEADS_LOOKBACK_DAYS)
                if latest is None
                else latest - timedelta(days=LEADS_OVERLAP_DAYS)
            )
            try:
                docs = provider.search(s, since)
            except Exception as e:  # noqa: BLE001 - one search must not stop the rest
                errors.append(f"{type(e).__name__}: {e}")
                continue
            store.save_leads(tk, line, docs, found=today)
            found += len(docs)
        message = f"{found} documents in {len(items)} searches"
        if errors:
            message += f"; {len(errors)} failed ({errors[0]})"
        _record(store, results, UpdateResult(f"{tk} leads", not errors, found, message), now)
    return UpdateReport(results)


def default_leads_provider() -> LeadsProvider:
    return FederalRegister()


def default_sentiment_providers() -> tuple[SentimentProvider, SupplyProvider]:
    return YahooSentiment(), LlamaSupply()


def record_account_snapshot(store: PriceStore, book: Book) -> date | None:
    """Store the account's value on the latest stored market day; None (nothing written) for an empty book,
    without prices, or when a held stock has no price (a gap must not become a false history point)."""
    if (
        not book.holdings and not book.cash
    ):  # nothing entered yet (fresh install): a $0 point breaks the chart
        return None
    prices = store.get_prices()
    if prices.empty:
        return None
    day, _ = market_days(prices, max(prices["date"]))
    v = account_value(adjust_holdings_for_splits(book, store.get_splits()), prices, day)
    if math.isnan(v["total"]):
        return None
    store.save_account_snapshot(day, v["total"], v["cash"], v["invested"])
    return day


def event_tickers(trades: list[Trade], watchlist: list[str]) -> list[str]:
    """Companies to fetch events for: everything traded or watched, minus the benchmark funds."""
    out: list[str] = []
    for t in [*(tr.ticker for tr in trades if tr.ticker), *watchlist]:
        if t not in out and t not in BENCHMARKS:
            out.append(t)
    return out


def default_event_providers(settings: Settings) -> tuple[EarningsProvider, FilingsProvider | None]:
    contact = sec_contact(load_user_settings(settings.settings_path))
    return YahooEarnings(), (SecFilings(contact) if contact else None)


def sec_problem_for(settings: Settings) -> str | None:
    return sec_setup_problem(settings.settings_path)


def main() -> None:
    """Fetch everything the app shows: the same path as the app's update button (Service.run_update)."""
    from vibetrader.services import Service  # services imports this module

    report = Service(Settings.from_env()).run_update()
    for r in report.results:
        print(f"{'OK  ' if r.ok else 'FAIL'} {r.ticker:<8} {r.message}")
    sys.exit(1 if report.failed else 0)


if __name__ == "__main__":
    main()
