"""The one API the UI calls. Returns DataFrames/dataclasses only, so a FastAPI layer can wrap it later."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd

from vibetrader.analysis import snapshot, technicals
from vibetrader.analysis.calls import find_calls, open_call_tickers, outcomes, summarize
from vibetrader.analysis.focus import FocusEntry, compare, data_line, data_problems
from vibetrader.analysis.focus import status_kind as _status_kind
from vibetrader.analysis.holders import holder_alerts, holder_rows
from vibetrader.analysis.indicators import indicators
from vibetrader.analysis.levels import order_levels
from vibetrader.analysis.moves import BENCHMARK as MOVE_BENCHMARK
from vibetrader.analysis.moves import Cause, DayMove, day_move, describe, move_causes, short_label
from vibetrader.analysis.moves import _closes as close_series
from vibetrader.analysis.quality import QUALITY_ICONS, Measure, measures, quality_summary  # noqa: F401 - icons re-exported for ui/
from vibetrader.analysis.review import Verdict, verdict
from vibetrader.analysis.risk import daily_sd, earnings_reaction, market_fit, month_range, own_groups
from vibetrader.config import (
    BENCHMARKS,
    MARKET_SERIES,
    Settings,
    load_user_settings,
    sec_contact,
    sec_setup_problem,
)
from vibetrader.importers.manual_csv import load_watchlist
from vibetrader.ledger.holdings import (
    Book,
    account_value,
    adjust_holdings_for_splits,
    positions_frame,
    read_holdings,
)
from vibetrader.market import filing_text
from vibetrader.market.events import EarningsProvider, FilingsProvider, earnings_timing
from vibetrader.market.facts import facts_by_item
from vibetrader.market.fedreg import LeadsProvider
from vibetrader.market.holders import InstitutionsProvider
from vibetrader.market.provider import PriceProvider
from vibetrader.market.sentiment import SentimentProvider, SupplyProvider
from vibetrader.models import HolderAlert, HoldersView, LineState, OrderLevelsView, StockState
from vibetrader.redlines.checks import ICONS as RED_LINE_ICONS  # noqa: F401 - re-exported for ui/
from vibetrader.redlines.checks import Inputs, LineResult, check_line, new_lead_count, summary
from vibetrader.redlines.params import (
    RedLinesError,
    RedLinesFile,
    lead_searches,
    list_redline_tickers,
    load_redlines,
    redline_coins,
    redlines_path,
)
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import (
    SEC_SETUP_MESSAGE,
    UpdateReport,
    UpdateResult,
    default_event_providers,
    default_institutions_provider,
    default_leads_provider,
    default_sentiment_providers,
    event_tickers,
    record_account_snapshot,
    run_events_update,
    run_facts_update,
    run_holders_update,
    run_insider_update,
    run_institutions_update,
    run_leads_update,
    run_sentiment_update,
    run_supply_update,
    run_update,
    tickers_to_update,
)
from vibetrader.valuation import briefing
from vibetrader.valuation.briefing import (
    ChangesView,
    lead_type,  # noqa: F401 - re-exported for ui/
)
from vibetrader.valuation.engine import Check, ValuationResult, evaluate, fix_share_scale
from vibetrader.valuation.flip import flip_test
from vibetrader.valuation.models import MODELS
from vibetrader.valuation.params import ValuationFile, list_tickers, load_valuation, valuation_path
from vibetrader.valuation.report import (
    band_table,
    cash_lines,
    changelog_table,
    facts_table,
    implied_lines,
    reality_lines,
    render_report,
    scenario_table,
    sensitivity_table,
    tree_lines,
)

SIGNAL_COLUMNS = ["rsi14", "above_sma50", "above_sma200", "macd_above_signal", "atr_pct", "volume_ratio"]
EARNINGS_SOON_DAYS = 14
NEXT_EARNINGS_COLUMNS = ["next_earnings", "earnings_timing", "days_to_earnings"]
OVERVIEW_COLUMNS = [
    "ticker",
    "weight",
    "market_value",
    "day_change_pct",
    "move",
    "close",
    "unrealized_pct",
    "band",
    "weighted",
    "weighted_vs_price",
    "overheat",
    "thesis",
    "quality",
    "review",
    *NEXT_EARNINGS_COLUMNS,
]
RISK_COLUMNS = [
    "ticker",
    "group",
    "market_value",
    "daily_sd",
    "month_sd",
    "month_usd",
    "next_earnings",
    "earnings_timing",
    "earnings_move",
    "earnings_count",
    "own_share",
    "beta",
]
GROUP_MARKS = ["🔵", "🟠", "🟣", "🟤", "🟡", "⚫"]  # colour + number, never colour alone
SOLO = "单独"
TIMING_ZH = {"before open": "盘前", "after close": "盘后", "during market": "盘中"}
WATCH_COLUMNS = [c for c in OVERVIEW_COLUMNS if c not in ("weight", "market_value", "unrealized_pct")]
BAD_FILE = "文件有误"
NO_QUALITY = "—"
NO_MOVE = "—"
NO_SEC_QUALITY = "—（无 SEC 数据）"
QUALITY_TTM_ITEMS = (
    "revenue_ttm",
    "gross_profit_ttm",
    "operating_income_ttm",
    "net_income_ttm",
    "operating_cash_flow_ttm",
)
NO_REDLINES = "—（未写）"
REVIEW_FORMS = ("10-Q", "10-K", "8-K", "10-Q/A", "10-K/A", "8-K/A")
FILING_VIEW_COLUMNS = ["filed", "ticker", "form", "description", "url", "accession"]


@dataclass
class DailyReview:
    day: date
    account: dict | None
    positions: pd.DataFrame
    benchmarks: dict[str, float]
    warnings: list[str]
    upcoming_earnings: pd.DataFrame  # held tickers reporting within EARNINGS_SOON_DAYS
    new_filings: pd.DataFrame  # filed since the previous market close


@dataclass
class Overview:
    """Every stock in one place: open positions by weight, plus watched / valued stocks not held."""

    day: date | None  # latest stored trading day
    account: dict | None  # account_value for that day (None: no holdings and no cash)
    holdings: pd.DataFrame  # OVERVIEW_COLUMNS, weight descending
    watch: pd.DataFrame  # WATCH_COLUMNS, by ticker
    notes: list[str]  # plain-Chinese problems worth a look (bad valuation file, missing or old price)


ORDER_EARNINGS_DAYS = 7  # 挂单参考 warns when earnings come within this many calendar days


@dataclass
class ValuationView:
    file: ValuationFile
    result: ValuationResult
    table: pd.DataFrame  # formatted scenario table (strings), as in the report
    changelog: str  # research/<TICKER>/changelog.md, "" when absent
    implied: list[str]  # what the price requires of the base case, formatted
    sensitivity: pd.DataFrame | None  # formatted base-case grid
    facts: pd.DataFrame | None = None  # latest SEC facts, plain labels; None when not fetched
    reality: list[str] = field(default_factory=list)  # scenarios vs today's revenue and share count
    raw_facts: dict = field(default_factory=dict)  # item → Fact, for the report
    facts_note: str | None = None  # why there are no facts, in plain words
    bands: pd.DataFrame | None = None  # price bands low → high with ranges; the one holding the price marked
    bands_from_file: bool = True  # False: split automatically from the bear/base/bull values
    history: pd.DataFrame | None = None  # changelog rows, newest first (None: no entries)
    model_label: str = ""  # plain name of the model, e.g. 远期 EV/Sales
    tree: list[str] = field(default_factory=list)  # the two events behind the probabilities, plain words
    cash: list[str] = field(default_factory=list)  # cash-flow check lines (a check only), plain words
    flip: str | None = None  # flip test line (a check only); None when it cannot be computed


@dataclass(frozen=True)
class QualityView:
    ticker: str
    measures: list[Measure]  # empty when reason is set
    as_of: date | None  # newest period among the 12-month items used
    form: str | None  # that fact's form, e.g. 10-Q
    reason: str | None  # why there is no check, in plain Chinese


@dataclass
class RiskView:
    """The 风险 board: per-stock risk for single-stock hedging, an account summary and move-together groups."""

    day: date | None
    table: pd.DataFrame  # RISK_COLUMNS, held stocks, largest position first
    summary: list[str]  # plain Chinese sentences
    groups: list[tuple[str, list[str], float]]  # label (e.g. "🔵 第 1 组"), tickers, average correlation
    notes: list[str]


@dataclass
class RedLinesView:
    """A stock's red lines, each checked (论文与红线 tab)."""

    ticker: str
    buy_reason: str
    overheat: list[LineResult]
    thesis_broken: list[LineResult]
    watch: list[str]
    error: str | None = None  # the file is unusable: why, and no lines


@dataclass
class FocusView:
    """今天要看的 on 总览: changes since the previous update, most urgent first."""

    day: date | None  # live market day
    baseline: date | None  # the snapshot compared with; None on the first run
    entries: list[FocusEntry]
    data: str | None  # one line about failed fetches of the latest update
    unchanged: int  # live stocks without an entry
    message: str | None  # first run / quiet day sentence


@dataclass
class CallReview:
    """判断复核: the app's calls (建议 changes, red lines turning 🔴) and how the stock did against QQQ afterwards."""

    summary: pd.DataFrame  # one row per 建议 label (held labels, then watched)
    red_lines: pd.DataFrame  # 过热红线 / 论文红线
    details: pd.DataFrame  # every call, newest first, with a Chinese `call` column
    first_day: date | None  # first saved snapshot day
    note: str | None  # no snapshots yet


class Service:
    def __init__(
        self,
        settings: Settings,
        provider: PriceProvider | None = None,
        today: Callable[[], date] = date.today,
        events: tuple[EarningsProvider, FilingsProvider | None] | None = None,
        sentiment: tuple[SentimentProvider | None, SupplyProvider | None] | None = None,
        leads: LeadsProvider | None = None,
        institutions: InstitutionsProvider | None = None,
    ):
        self.settings = settings
        self.provider = provider
        self.today = today
        self.events = events  # None: Yahoo earnings + SEC filings when a contact is configured
        # None: Yahoo + DefiLlama, but only on a real run (no price provider given); tests pass fakes
        self.sentiment = sentiment
        self.leads = leads  # None: the Federal Register, but only on a real run (like sentiment)
        self.institutions = institutions  # None: Yahoo, but only on a real run (like sentiment)
        self.store = PriceStore(settings.db_path)

    # --- inputs -------------------------------------------------------------------------------------------
    def _raw_book(self) -> Book:
        path = self.settings.holdings_path
        return read_holdings(path) if path.exists() else Book([], 0.0)

    def _book(self) -> Book:
        """holdings.csv, split-adjusted (empty when the file doesn't exist yet)."""
        return adjust_holdings_for_splits(self._raw_book(), self.store.get_splits())

    def _held(self) -> list[str]:
        return [h.ticker for h in self._raw_book().holdings]

    def _watchlist(self) -> list[str]:
        return load_watchlist(self.settings.watchlist_path)

    def _tracked(self) -> list[str]:
        """Watchlist plus stocks with a valuation or red-lines file: all get prices and events."""
        return list(dict.fromkeys([*self._watchlist(), *self.valuation_tickers(), *self.redline_tickers()]))

    def _sec_tickers(self) -> list[str]:
        """Every company the app knows gets SEC facts: held, valued, red-lined and watched."""
        return sorted({*self._held(), *self._tracked()})

    # --- dates --------------------------------------------------------------------------------------------
    def trading_days(self) -> list[date]:
        days = self.store.get_prices([BENCHMARKS[0]])["date"]
        if days.empty:
            days = self.store.get_prices()["date"]
        return sorted(set(days))

    def review_days(self) -> list[date]:
        """Days 每日复盘 offers: market days from the holdings file's newest date on. Earlier days would value
        today's holdings at old prices. No date in the file, or none of those days stored yet → the latest day."""
        days = self.trading_days()
        start = self._raw_book().updated
        recent = [d for d in days if start and d >= start]
        return recent or days[-1:]

    def latest_day(self) -> date | None:
        days = self.trading_days()
        return days[-1] if days else None

    def _as_of(self, as_of: date | None) -> date:
        return as_of or self.latest_day() or self.today()

    # --- views --------------------------------------------------------------------------------------------
    def account_history(self, end: date | None = None) -> pd.DataFrame:
        """The account's value per day, as stored by each price update (date, total, cash, invested)."""
        h = self.store.account_snapshots()
        return h[h["date"] <= end].reset_index(drop=True) if end is not None else h

    def benchmark_prices(self, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        return self.store.get_prices(list(BENCHMARKS), start=start, end=end)

    def daily_review(self, day: date) -> DailyReview:
        book = self._book()
        prices = self.store.get_prices()
        account = account_value(book, prices, day) if book.holdings or book.cash else None
        positions = positions_frame(book, prices, day)
        positions = positions.sort_values("day_pnl", ascending=False, na_position="last").reset_index(
            drop=True
        )
        positions["move"] = [self.move_cell(t, day) for t in positions["ticker"]]
        warnings = []
        for p in positions.itertuples():
            if p.price_date is None:
                warnings.append(f"{p.ticker} 在 {day} 及之前没有价格")
            elif p.stale:
                warnings.append(f"{p.ticker} 的最新价格是 {p.price_date} 的")
        _, prev = snapshot.market_days(prices, day)
        upcoming = self.upcoming_earnings(as_of=day, tickers=list(positions["ticker"]))
        new_filings = self.filings(
            self._event_tickers(), since=prev + timedelta(days=1) if prev else day, until=day
        )
        return DailyReview(
            day=day,
            account=account,
            positions=positions,
            benchmarks=snapshot.benchmark_changes(prices, BENCHMARKS, day),
            warnings=warnings,
            upcoming_earnings=upcoming,
            new_filings=new_filings,
        )

    def _closes(self, ticker: str, as_of: date) -> pd.Series:
        df = self.store.get_prices([ticker], end=as_of)
        return pd.Series(df["close"].to_numpy(), index=list(df["date"]))

    def _signals(self, ticker: str, as_of: date) -> dict:
        return technicals.latest_signals(
            technicals.add_technicals(self.store.get_prices([ticker], end=as_of))
        )

    def holdings(self, as_of: date | None = None) -> pd.DataFrame:
        as_of = self._as_of(as_of)
        df = positions_frame(self._book(), self.store.get_prices(), as_of)
        ind = pd.DataFrame(
            [{**indicators(self._closes(t, as_of)), **self._signals(t, as_of)} for t in df["ticker"]],
            index=df.index,
        )
        if df.empty:
            return df
        out = pd.concat([df, ind], axis=1)
        return out.merge(self.next_earnings(list(out["ticker"])), on="ticker", how="left")

    def allocation(self, by: Literal["ticker", "sector"]) -> pd.DataFrame:
        book = self._book()
        h = positions_frame(book, self.store.get_prices(), self._as_of(None))
        labels = [s or "未分类" for s in h["sector"]] if by == "sector" else list(h["ticker"])
        df = pd.DataFrame(
            {"label": labels, "market_value": list(h["market_value"])}, columns=["label", "market_value"]
        )
        df = df.groupby("label", as_index=False, sort=False)["market_value"].sum(min_count=1)
        if book.cash:
            df = pd.concat(
                [df, pd.DataFrame({"label": ["现金"], "market_value": [book.cash]})], ignore_index=True
            )
        df["weight"] = df["market_value"] / df["market_value"].sum(skipna=False)
        return df

    def position_detail(self, ticker: str) -> pd.DataFrame:
        """Daily bars with technical indicators."""
        return technicals.add_technicals(self.store.get_prices([ticker]))

    def watchlist_table(self, as_of: date | None = None) -> pd.DataFrame:
        as_of = self._as_of(as_of)
        prices = self.store.get_prices()
        rows = []
        for tk in self._watchlist():
            s = self._closes(tk, as_of)
            close, pdate = snapshot.close_on_or_before(prices, tk, as_of)
            prev = s.iloc[-2] if len(s) >= 2 else float("nan")
            rows.append(
                {
                    "ticker": tk,
                    "close": close,
                    "price_date": pdate,
                    "day_change_pct": close / prev - 1 if prev else float("nan"),
                    **indicators(s),
                    **self._signals(tk, as_of),
                }
            )
        df = pd.DataFrame(
            rows,
            columns=[
                "ticker",
                "close",
                "price_date",
                "day_change_pct",
                "sma50",
                "sma200",
                "high_52w",
                "low_52w",
                "pct_from_high",
                "pct_from_low",
                *SIGNAL_COLUMNS,
            ],
        )
        return df.merge(self.next_earnings(list(df["ticker"])), on="ticker", how="left")

    # --- events -------------------------------------------------------------------------------------------
    def _event_tickers(self) -> list[str]:
        return event_tickers([], [*self._held(), *self._tracked()])

    def _future_earnings(self, tickers: list[str], as_of: date) -> pd.DataFrame:
        e = self.store.get_earnings(tickers)
        e = e[[w.date() >= as_of for w in e["when"]]] if not e.empty else e
        return e.sort_values("when") if not e.empty else e

    def next_earnings(self, tickers: list[str], as_of: date | None = None) -> pd.DataFrame:
        """Per ticker: next earnings date, before open / after close, and days until it (from today)."""
        as_of = as_of or self.today()
        nxt = self._future_earnings(tickers, as_of).groupby("ticker", as_index=False).first()
        rows = {
            r.ticker: (r.when.date(), earnings_timing(r.when), (r.when.date() - as_of).days)
            for r in nxt.itertuples()
        }
        return pd.DataFrame(
            [
                {
                    "ticker": t,
                    **dict(zip(NEXT_EARNINGS_COLUMNS, rows.get(t, (None, None, None)), strict=True)),
                }
                for t in tickers
            ],
            columns=["ticker", *NEXT_EARNINGS_COLUMNS],
        )

    def upcoming_earnings(
        self, days: int = EARNINGS_SOON_DAYS, as_of: date | None = None, tickers: list[str] | None = None
    ) -> pd.DataFrame:
        """Earnings within `days` of `as_of` (default today) for `tickers` (default: current holdings)."""
        as_of = as_of or self.today()
        if tickers is None:
            tickers = list(self.holdings()["ticker"])
        e = self._future_earnings(tickers, as_of)
        rows = [
            {
                "ticker": r.ticker,
                "date": r.when.date(),
                "timing": earnings_timing(r.when),
                "days": (r.when.date() - as_of).days,
                "eps_estimate": r.eps_estimate,
            }
            for r in e.itertuples()
            if (r.when.date() - as_of).days <= days
        ]
        return pd.DataFrame(rows, columns=["ticker", "date", "timing", "days", "eps_estimate"])

    def earnings_history(self, ticker: str) -> pd.DataFrame:
        e = self.store.get_earnings([ticker])
        rows = [
            {
                "date": r.when.date(),
                "timing": earnings_timing(r.when),
                "eps_estimate": r.eps_estimate,
                "eps_reported": r.eps_reported,
                "surprise_pct": r.surprise_pct,
            }
            for r in e.itertuples()
        ]
        df = pd.DataFrame(rows, columns=["date", "timing", "eps_estimate", "eps_reported", "surprise_pct"])
        return df.sort_values("date", ascending=False).reset_index(drop=True)

    def filings(
        self, tickers: list[str] | None = None, since: date | None = None, until: date | None = None
    ) -> pd.DataFrame:
        f = self.store.get_filings(tickers, since=since, until=until)
        return f[FILING_VIEW_COLUMNS].reset_index(drop=True)

    def sec_configured(self) -> bool:
        return sec_contact(load_user_settings(self.settings.settings_path)) is not None

    def sec_problem(self) -> str | None:
        """Why SEC filings are off, in plain words (never includes the contact itself)."""
        return sec_setup_problem(self.settings.settings_path)

    # --- data ---------------------------------------------------------------------------------------------
    def data_status(self) -> pd.DataFrame:
        st = self.store.fetch_status()
        latest = self.latest_day()
        st["kind"] = [_status_kind(t) for t in st["ticker"]]
        st["stale"] = [
            k == "prices" and (d is None or (latest is not None and d < latest))
            for k, d in zip(st["kind"], st["last_date"], strict=True)
        ]
        return st

    def run_update(self) -> UpdateReport:
        """Prices for everything (incl. benchmarks), then earnings and SEC filings for companies."""
        real = self.provider is None
        if real:
            from vibetrader.market.yahoo import YahooProvider

            self.provider = YahooProvider()
        today = self.today()
        starts = tickers_to_update([], [*self._held(), *self._tracked(), *self._open_call_tickers()], today)
        report = run_update(self.provider, self.store, starts, today, datetime.now())
        earnings, filings = self.events or default_event_providers(self.settings)
        events = run_events_update(
            earnings, filings, self.store, self._event_tickers(), today, datetime.now()
        )
        facts = run_facts_update(filings, self.store, self._sec_tickers(), datetime.now())
        insider = run_insider_update(filings, self.store, self.redline_tickers(), today, datetime.now())
        holders = run_holders_update(filings, self.store, self.redline_tickers(), datetime.now())
        owners = self.institutions or (default_institutions_provider() if real else None)
        inst = run_institutions_update(owners, self.store, self.redline_tickers(), today, datetime.now())
        crowd, supply = self.sentiment or (default_sentiment_providers() if real else (None, None))
        senti = run_sentiment_update(crowd, self.store, self.redline_tickers(), today, datetime.now())
        coins = run_supply_update(supply, self.store, self.redline_coins(), datetime.now())
        finder = self.leads or (default_leads_provider() if real else None)
        searches = lead_searches(self.settings.research_dir)
        leads = run_leads_update(finder, self.store, searches, today, datetime.now())
        record_account_snapshot(self.store, self._raw_book())
        focus = self._save_focus_snapshot()
        return UpdateReport(
            report.results
            + events.results
            + facts.results
            + insider.results
            + holders.results
            + inst.results
            + senti.results
            + coins.results
            + leads.results
            + focus
        )

    # --- valuation ----------------------------------------------------------------------------------------
    def valuation_tickers(self) -> list[str]:
        return list_tickers(self.settings.research_dir)

    def _research(self, ticker: str) -> Path:
        if self.settings.research_dir is None:
            raise FileNotFoundError(2, "no research folder configured", "research")
        return Path(self.settings.research_dir) / ticker.upper()

    def valuation(self, ticker: str, price: float | None = None, file: Path | None = None) -> ValuationView:
        """Recompute the valuation file against the latest stored close (or `price`, for what-ifs).

        `file`: another parameter file (a proposal) instead of research/<TICKER>/valuation.yaml.
        Raises ValuationError for an unusable file. No stored close → the file's own price, flagged.
        """
        folder = self._research(ticker)
        vf = load_valuation(Path(file) if file is not None else valuation_path(folder.parent, ticker))
        tk = ticker.upper()  # prices are fetched by folder name
        result, facts = self._evaluate(vf, tk, price)
        if vf.ticker != tk:
            result.checks.insert(0, Check("error", f"参数文件写的代码是 {vf.ticker}，但所在文件夹是 {tk}"))
        log = folder / "changelog.md"
        changelog = log.read_text(encoding="utf-8") if log.exists() else ""
        return ValuationView(
            vf,
            result,
            scenario_table(vf, result),
            changelog,
            implied_lines(vf, result),
            sensitivity_table(result, vf),
            facts_table(facts) if facts else None,
            reality_lines(vf, result),
            facts,
            None if facts else self._facts_note(tk),
            band_table(result),
            bool(vf.bands),
            changelog_table(changelog),
            MODELS[vf.model].label,
            tree_lines(vf, result),
            cash_lines(vf, result),
            self._flip_line(vf, result),
        )

    def _flip_line(self, vf: ValuationFile, result: ValuationResult) -> str | None:
        if result.price is None or result.price_date is None:
            return None
        flip = flip_test(vf, result.price, result.price_date, self.today())
        return flip.text if flip else None

    def _evaluate(
        self, vf: ValuationFile, tk: str, price: float | None = None
    ) -> tuple[ValuationResult, dict]:
        """The file against the latest stored close (or a what-if price), with SEC facts and the 10-year yield."""
        what_if = price is not None
        if what_if:
            price_date = self.today()
        else:
            close, price_date = snapshot.close_on_or_before(self.store.get_prices([tk]), tk, self.today())
            price = None if price_date is None else close
        facts = fix_share_scale(vf, facts_by_item(self.store.get_facts(tk)))
        tnx, tnx_date = snapshot.close_on_or_before(self.store.get_prices(["^TNX"]), "^TNX", self.today())
        result = evaluate(
            vf,
            price,
            price_date,
            self.today(),
            what_if=what_if,
            facts=facts,
            tnx=None if tnx_date is None else tnx,
        )
        return result, facts

    # --- stock-centred views --------------------------------------------------------------------------------
    def _valuation_cells(self, tk: str) -> tuple[dict, str | None, ValuationResult | str]:
        """Band, weighted value and its gap to the price for the overview; a note instead when the file is bad.
        Also the result itself (or the file's error), so the holding review needs no second evaluation."""
        nan = float("nan")
        try:
            vf = load_valuation(valuation_path(Path(self.settings.research_dir), tk))
        except ValueError as e:  # ValuationError names the file and the field
            cells = {"band": BAD_FILE, "weighted": nan, "weighted_vs_price": nan}
            return cells, f"{tk} 的估值文件有误：{e}", str(e)
        r, _ = self._evaluate(vf, tk)
        weighted = nan if r.weighted is None else r.weighted
        if r.price_from_file:  # no stored close: no gap next to a missing price; the band is the file price's
            band = f"{r.band}（按参数文件价格）" if r.band else r.band
            return {"band": band, "weighted": weighted, "weighted_vs_price": nan}, None, r
        gap = weighted / r.price - 1 if r.price and not math.isnan(weighted) else nan
        return {"band": r.band, "weighted": weighted, "weighted_vs_price": gap}, None, r

    def overview(self) -> Overview:
        """Open positions by weight and the other stocks the app knows, with their valuation at a glance."""
        return self._overview_full()[0]

    def _overview_full(self) -> tuple[Overview, dict[str, RedLinesView | None]]:
        """The overview plus each red-lined stock's checked lines (for the focus list)."""
        day = self.latest_day()
        if day is None:
            empty_ov = Overview(
                None, None, pd.DataFrame(columns=OVERVIEW_COLUMNS), pd.DataFrame(columns=WATCH_COLUMNS), []
            )
            return empty_ov, {}
        book = self._book()
        prices = self.store.get_prices()
        account = account_value(book, prices, day) if book.holdings or book.cash else None
        notes: list[str] = []
        valued = self.valuation_tickers()
        cells, results = {}, {}
        for tk in valued:
            cells[tk], note, results[tk] = self._valuation_cells(tk)
            if note:
                notes.append(note)
        empty = {"band": None, "weighted": float("nan"), "weighted_vs_price": float("nan")}
        lines, views = {}, {}
        for tk in self.redline_tickers():
            lines[tk], note, views[tk] = self._redline_cells(tk)
            if note:
                notes.append(note)
        no_lines = {"overheat": NO_REDLINES, "thesis": NO_REDLINES}
        quality = {tk: self._quality_cell(tk) for tk in self._sec_tickers()}  # no price work

        def review(tk: str, held: bool, move: str) -> str:
            q = quality.get(tk, NO_QUALITY)
            return self._verdict(tk, held, results.get(tk), views.get(tk), q, move).label

        h = self.holdings(day)
        rows = []
        for p in h.itertuples() if not h.empty else []:
            if p.price_date is None:
                notes.append(f"{p.ticker} 没有价格数据")
            elif p.stale:
                notes.append(f"{p.ticker} 的最新价格是 {p.price_date} 的")
            move = self.move_cell(p.ticker, day)
            rows.append(
                {
                    **p._asdict(),
                    **cells.get(p.ticker, empty),
                    **lines.get(p.ticker, no_lines),
                    "quality": quality.get(p.ticker, NO_QUALITY),
                    "move": move,
                    "review": review(p.ticker, True, move),
                }
            )
        holdings = (
            pd.DataFrame(rows, columns=[*h.columns, *empty, *no_lines, "quality", "move", "review"])
            if rows
            else pd.DataFrame()
        )
        holdings = (
            holdings.sort_values("market_value", ascending=False, na_position="last").reset_index(drop=True)
            if rows
            else pd.DataFrame(columns=OVERVIEW_COLUMNS)
        )

        held = set(holdings["ticker"])
        watch_rows = []
        for tk in sorted({*self._watchlist(), *valued, *lines} - held):
            close, pdate = snapshot.close_on_or_before(prices, tk, day)
            s = self._closes(tk, day)
            prev = s.iloc[-2] if len(s) >= 2 else float("nan")
            close = close if pdate is not None else float("nan")
            move = self.move_cell(tk, day)
            watch_rows.append(
                {
                    "ticker": tk,
                    "day_change_pct": close / prev - 1 if prev else float("nan"),
                    "close": close,
                    **cells.get(tk, empty),
                    **lines.get(tk, no_lines),
                    "quality": quality.get(tk, NO_QUALITY),
                    "move": move,
                    "review": review(tk, False, move),
                }
            )
        watch = pd.DataFrame(
            watch_rows,
            columns=["ticker", "day_change_pct", "move", "close", *empty, *no_lines, "quality", "review"],
        )
        watch = watch.merge(self.next_earnings(list(watch["ticker"])), on="ticker", how="left")
        return Overview(day, account, holdings[OVERVIEW_COLUMNS], watch[WATCH_COLUMNS], notes), views

    # --- focus list -----------------------------------------------------------------------------------------
    @staticmethod
    def _stock_states(
        ov: Overview, views: dict[str, RedLinesView | None], alerts: dict[str, tuple[HolderAlert, ...]]
    ) -> list[StockState]:
        """One StockState per 总览 row (held, then watched), from the cells the overview already computed."""

        def num(v) -> float | None:
            return None if v is None or pd.isna(v) else float(v)

        def lines(tk: str) -> tuple[LineState, ...] | None:
            v = views.get(tk)
            if v is None:
                return ()
            if v.error:
                return None
            return tuple(
                LineState(group, r.text, r.state, r.review_due, r.new_leads)
                for group, rs in (("overheat", v.overheat), ("thesis_broken", v.thesis_broken))
                for r in rs
            )

        out = []
        for frame, held in ((ov.holdings, True), (ov.watch, False)):
            for r in frame.itertuples():
                band = r.band if isinstance(r.band, str) else None
                out.append(
                    StockState(
                        r.ticker,
                        held,
                        num(r.close),
                        band,
                        num(r.weighted),
                        r.review,
                        r.move,
                        lines(r.ticker),
                        alerts.get(r.ticker, ()),
                    )
                )
        return out

    def _save_focus_snapshot(self) -> list[UpdateResult]:
        """Save today's states; a failure is one FAIL row, never an aborted update (the fetches are already done)."""
        try:
            ov, views = self._overview_full()
            if ov.day is None:
                return []
            rows = self._stock_states(ov, views, self._all_holder_alerts())
            self.store.save_focus_snapshot(ov.day, rows)
        except Exception as e:  # noqa: BLE001 - any engine or check error
            return [UpdateResult("focus snapshot", False, 0, f"{type(e).__name__}: {e}")]
        return [UpdateResult("focus snapshot", True, len(rows), f"{len(rows)} stocks saved for {ov.day}")]

    def focus(self) -> FocusView:
        """今天要看的: what changed since the previous market day's snapshot, plus earnings soon and failed fetches."""
        return self._focus(*self._overview_full())

    def overview_and_focus(self) -> tuple[Overview, FocusView]:
        """Both for the 总览 page, from one overview computation."""
        ov, views = self._overview_full()
        return ov, self._focus(ov, views)

    def _focus(self, ov: Overview, views: dict[str, RedLinesView | None]) -> FocusView:
        if ov.day is None:
            return FocusView(None, None, [], None, 0, None)
        live = self._stock_states(ov, views, self._all_holder_alerts())
        before = self.store.focus_snapshot_before(ov.day)
        baseline, rows = before if before else (None, None)
        ne = self.next_earnings([s.ticker for s in live])
        earnings = {
            r.ticker: (int(r.days_to_earnings), r.earnings_timing)
            for r in ne.itertuples()
            if r.days_to_earnings is not None and not pd.isna(r.days_to_earnings)
        }
        entries = compare(live, rows, earnings, NO_MOVE, baseline)
        tracked = {
            *self._held(),
            *self._tracked(),
            *self._open_call_tickers(),
            *BENCHMARKS,
            *MARKET_SERIES,
            *self.redline_coins(),
        }
        data = data_line(data_problems(self.data_status(), tracked))
        with_entry = {e.ticker for e in entries}
        unchanged = sum(s.ticker not in with_entry for s in live)
        if baseline is None:
            message = "还没有上一次更新的记录，从下次更新开始比较变化。"
        elif not entries and data is None:
            message = f"与 {baseline} 相比没有变化。"
        else:
            message = None
        return FocusView(ov.day, baseline, entries, data, unchanged, message)

    # --- call review ----------------------------------------------------------------------------------------
    def _market_days(self) -> list[date]:
        return sorted(set(self.store.get_prices([MOVE_BENCHMARK])["date"]))

    def _open_call_tickers(self) -> list[str]:
        """Tickers with a call younger than 63 market days: their prices are still needed, even off 总览."""
        snaps = self.store.focus_snapshots()
        return sorted(open_call_tickers(snaps, self._market_days())) if not snaps.empty else []

    def call_review(self) -> CallReview:
        snaps = self.store.focus_snapshots()
        if snaps.empty:
            empty = pd.DataFrame()
            note = "还没有保存的判断：每次更新会保存一次，之后这里才有内容。"
            return CallReview(empty, empty, pd.DataFrame(columns=["date", "ticker", "call"]), None, note)
        calls = find_calls(snaps)
        tickers = sorted({c.ticker for c in calls} | {MOVE_BENCHMARK})
        out = outcomes(calls, self.store.get_prices(tickers), benchmark=MOVE_BENCHMARK)
        names = {"overheat": "过热红线", "thesis_broken": "论文红线"}
        red = summarize(out, ("overheat", "thesis_broken"))
        red["group"] = red["group"].map(names)
        details = out.assign(
            call=[
                label if kind == "review" else f"{names[kind]}越线：「{label}」"
                for kind, label in zip(out["kind"], out["label"], strict=True)
            ]
        ).sort_values(["date", "ticker"], ascending=[False, True], kind="stable")
        return CallReview(
            summarize(out, ("review",)), red, details.reset_index(drop=True), min(snaps["date"]), None
        )

    # --- order levels ----------------------------------------------------------------------------------------
    def order_levels(self, ticker: str, side: str = "buy") -> OrderLevelsView:
        """挂单参考: reference prices on one side of the latest close with past fill rates; never a suggested price."""
        tk = ticker.upper()
        bars = self.position_detail(tk)
        if bars.empty:
            return OrderLevelsView(tk, side, None, None, [], None, f"还没有 {tk} 的价格数据。")
        last = bars.iloc[-1]
        levels = order_levels(bars, side, self._band_edges(tk))
        note = None
        ne = self.next_earnings([tk])
        days = ne["days_to_earnings"].iloc[0] if not ne.empty else None
        if days is not None and not pd.isna(days) and 0 <= int(days) <= ORDER_EARNINGS_DAYS:
            when = "今天" if int(days) == 0 else f"{int(days)} 天后"
            note = f"{when}发布财报：财报前后价格可能跳空，挂单可能以远离预期的价格成交或完全错过。"
        return OrderLevelsView(tk, side, float(last["close"]), last["date"], levels, note, None)

    def _band_edges(self, tk: str) -> list[tuple[str, float]]:
        """The valuation file's price bands as named edges ("基准区间上沿", 60.0); none when there is no usable file."""
        if self.settings.research_dir is None:
            return []
        try:
            vf = load_valuation(valuation_path(Path(self.settings.research_dir), tk))
        except Exception:  # noqa: BLE001 - no file or a broken one: technical levels only
            return []
        out = []
        for b in vf.bands:
            if b.low is not None:
                out.append((f"{b.label}下沿", b.low))
            if b.high is not None:
                out.append((f"{b.label}上沿", b.high))
        return out

    # --- holders ---------------------------------------------------------------------------------------------
    def holders(self, ticker: str) -> HoldersView:
        """13D/13G holders above 5% (newest first, each compared with its previous filing) and Yahoo's latest snapshot."""
        tk = ticker.upper()
        inst = self.store.latest_institutions(tk)
        return HoldersView(tk, holder_rows(self.store.holder_filings(tk), self._yahoo_names(inst)), inst)

    @staticmethod
    def _yahoo_names(inst) -> tuple[str, ...]:
        return tuple(h.name for h in inst.holders) if inst is not None else ()

    def _all_holder_alerts(self) -> dict[str, tuple[HolderAlert, ...]]:
        return {t: self.holder_alerts(t) for t in self.redline_tickers()}

    def holder_alerts(self, ticker: str) -> tuple[HolderAlert, ...]:
        tk = ticker.upper()
        names = self._yahoo_names(self.store.latest_institutions(tk))
        return holder_alerts(holder_rows(self.store.holder_filings(tk), names))

    # --- red lines --------------------------------------------------------------------------------------------
    def redline_tickers(self) -> list[str]:
        return list_redline_tickers(self.settings.research_dir)

    def redline_coins(self) -> list[str]:
        return redline_coins(self.settings.research_dir)

    def _redline_inputs(self, tk: str) -> Inputs:
        """Everything the checks read, from the store and the valuation file (when it is usable)."""
        today = self.today()
        close, pdate = snapshot.close_on_or_before(self.store.get_prices([tk]), tk, today)
        price = None if pdate is None else float(close)
        values = None
        try:
            vf = load_valuation(valuation_path(Path(self.settings.research_dir), tk))
            r, _ = self._evaluate(vf, tk)
            if not r.price_from_file:
                values = {s: r.value(s) for s in ("bear", "base", "bull")}
        except (ValueError, OSError, TypeError):  # no file or a bad one: the value check says so
            values = None
        bars = technicals.add_technicals(self.store.get_prices([tk], end=today))
        last = bars.iloc[-1] if not bars.empty else None
        filings = self.store.get_filings([tk])
        review = filings[filings["form"].isin(REVIEW_FORMS)]["filed"]
        return Inputs(
            today=today,
            price=price,
            price_date=pdate,
            values=values,
            rsi=None if last is None else float(last["rsi14"]),
            sma200=None if last is None else float(last["sma200"]),
            facts=facts_by_item(self.store.get_facts(tk)),
            insider=self.store.get_insider(tk, today - timedelta(days=365)),
            latest_filing=max(review) if not review.empty else None,
            insider_fetched=self.store.last_ok_fetch(f"{tk} insider") is not None,
            sentiment=self.store.latest_sentiment(tk),
            supply={c: self.store.get_series(f"{c} supply") for c in self.redline_coins()},
            leads=self.store.get_leads(tk),
        )

    def redlines(self, ticker: str) -> RedLinesView | None:
        """A stock's red lines, each checked; None when it has no redlines.yaml."""
        tk = ticker.upper()
        if self.settings.research_dir is None:
            return None
        path = redlines_path(Path(self.settings.research_dir), tk)
        if not path.exists():
            return None
        try:
            rf = load_redlines(path)
        except RedLinesError as e:
            return RedLinesView(tk, "", [], [], [], str(e))
        x = self._redline_inputs(tk)
        return RedLinesView(
            tk,
            rf.buy_reason,
            [check_line(line, x) for line in rf.overheat],
            [check_line(line, x) for line in rf.thesis_broken],
            rf.watch,
        )

    def _redlines_file(self, tk: str) -> tuple[RedLinesFile | None, str | None]:
        """The red-lines file for the briefing, or (None, the error) when it exists but cannot be read."""
        if self.settings.research_dir is None:
            return None, None
        path = redlines_path(Path(self.settings.research_dir), tk)
        if not path.exists():
            return None, None
        try:
            return load_redlines(path), None
        except RedLinesError as e:
            return None, str(e)

    def redline_summary(self, ticker: str) -> str | None:
        """One line for the stock page, e.g. "过热 🟢 0/2 · 论文 🟡 0/5"; None without a usable red-lines file."""
        v = self.redlines(ticker)
        if v is None or v.error:
            return None
        return f"过热 {summary(v.overheat)} · 论文 {summary(v.thesis_broken)}"

    def _redline_cells(self, tk: str) -> tuple[dict, str | None, RedLinesView | None]:
        """The two overview cells (过热, 论文), or 文件有误 and a note; also the view for the holding review."""
        v = self.redlines(tk)
        if v is None:
            return {"overheat": NO_REDLINES, "thesis": NO_REDLINES}, None, None
        if v.error:
            return {"overheat": BAD_FILE, "thesis": BAD_FILE}, f"{tk} 的红线文件有误：{v.error}", v
        thesis = summary(v.thesis_broken)
        n = new_lead_count([*v.overheat, *v.thesis_broken])
        if n:
            thesis += f" · 线索 {n}"
        return {"overheat": summary(v.overheat), "thesis": thesis}, None, v

    # --- risk board -------------------------------------------------------------------------------------------
    def risk(self) -> RiskView:
        """风险: each held stock's typical move, one-month range, earnings reaction, own share and beta; the account's
        change if QQQ falls 5%; and the groups whose own parts move together. No verdicts."""
        day = self.latest_day()
        h = self.holdings(day) if day is not None else pd.DataFrame()
        if h.empty:
            return RiskView(day, pd.DataFrame(columns=RISK_COLUMNS), [], [], ["没有持仓"])
        tickers = list(h["ticker"])
        prices = self.store.get_prices([*tickers, MOVE_BENCHMARK], end=day)
        closes = {tk: close_series(prices, tk) for tk in tickers}
        market = close_series(prices, MOVE_BENCHMARK)
        earnings = self.store.get_earnings(tickers)
        nxt = self.next_earnings(tickers).set_index("ticker")
        rows = []
        for p in h.itertuples():
            c = closes[p.ticker]
            sd = daily_sd(c)
            beta, own = market_fit(c, market)
            whens = list(earnings.loc[earnings["ticker"] == p.ticker, "when"])
            move, count = earnings_reaction(c, whens, day)
            month = month_range(sd)
            e = nxt.loc[p.ticker] if p.ticker in nxt.index else None
            rows.append(
                {
                    "ticker": p.ticker,
                    "group": SOLO,
                    "market_value": p.market_value,
                    "daily_sd": sd,
                    "month_sd": month,
                    "month_usd": p.market_value * month,
                    "next_earnings": None if e is None else e["next_earnings"],
                    "earnings_timing": "" if e is None else TIMING_ZH.get(e["earnings_timing"], ""),
                    "earnings_move": move,
                    "earnings_count": count,
                    "own_share": own,
                    "beta": beta,
                }
            )
        table = (
            pd.DataFrame(rows, columns=RISK_COLUMNS)
            .sort_values("market_value", ascending=False, na_position="last")
            .reset_index(drop=True)
        )

        account = account_value(self._book(), self.store.get_prices(), day)
        total = account.get("total", float("nan"))
        if table["market_value"].isna().any() or total is None or math.isnan(total) or total <= 0:
            first = "有持仓缺少价格，暂不计算账户合计。"
        else:
            betas = table["beta"].fillna(1.0)
            loss = float((table["market_value"] * betas).sum() * 0.05)
            sign = "−" if loss >= 0 else "+"  # an inverse fund can make a QQQ fall a gain
            first = f"QQQ 跌 5% → 账户约 {sign}${abs(loss):,.0f}（{sign}{abs(loss) / total:.1%}）"
            unmeasured = int(table["beta"].isna().sum())
            if unmeasured:
                first += f"（{unmeasured} 只股票上市不久，按与大盘同幅度估算）"
        found, short, count = own_groups({tk: c for tk, c in closes.items() if not c.empty}, market)
        groups = [
            (f"{GROUP_MARKS[i % len(GROUP_MARKS)]} 第 {i + 1} 组", members, corr)
            for i, (members, corr) in enumerate(found)
        ]
        for label, members, _ in groups:
            table.loc[table["ticker"].isin(members), "group"] = label
        no_prices = [tk for tk, c in closes.items() if c.empty]
        table.loc[table["ticker"].isin([*short, *no_prices]), "group"] = "—"
        count += len(no_prices)
        notes = [f"{tk} 历史太短，未参与分组" for tk in [*short, *no_prices]]
        solo = [tk for tk in tickers if tk in set(table.loc[table["group"] == SOLO, "ticker"])]
        unplaced = [*short, *no_prices]
        parts = [f"{len(groups)} 个一起涨跌的组合"] if groups else []
        if solo:
            parts.append(f"{len(solo)} 只单独的股票（{'、'.join(solo)}）")
        if unplaced:
            parts.append(f"{len(unplaced)} 只历史太短未分组（{'、'.join(unplaced)}）")
        summary = [first, f"{len(tickers)} 只股票相当于 {count} 个独立方向：{' + '.join(parts)}"]
        return RiskView(day, table, summary, groups, notes)

    # --- holding review ---------------------------------------------------------------------------------------
    def _verdict(
        self,
        tk: str,
        held: bool,
        valuation: ValuationResult | str | None,
        view: RedLinesView | None,
        quality_cell: str,
        move_cell: str,
    ) -> Verdict:
        lines = None if view is None else view.error or [*view.overheat, *view.thesis_broken]
        extra = []
        if quality_cell == NO_SEC_QUALITY:
            extra.append("没有 SEC 财报数据")
        elif quality_cell != NO_QUALITY:
            extra.append(f"质量体检 {quality_cell}")
        if move_cell != NO_MOVE:
            extra.append(f"异动：{move_cell}")
        if view is not None and view.buy_reason:
            extra.append(f"买入理由：{view.buy_reason}")
        return verdict(held, valuation, lines, extra)

    def review(self, ticker: str) -> Verdict:
        """持仓复核: 可以加仓 / 继续持有 / 考虑减仓 (watched: 可以买入 / 继续观察 / 暂不买入) with its reasons."""
        tk = ticker.upper()
        valuation: ValuationResult | str | None = None
        if tk in self.valuation_tickers():
            try:
                vf = load_valuation(valuation_path(Path(self.settings.research_dir), tk))
                valuation, _ = self._evaluate(vf, tk)
            except ValueError as e:
                valuation = str(e)
        day = self.latest_day()
        h = self.holdings(day) if day is not None else pd.DataFrame()
        held = not h.empty and tk in set(h["ticker"])
        move = self.move_cell(tk, day) if day is not None else NO_MOVE
        return self._verdict(tk, held, valuation, self.redlines(tk), self._quality_cell(tk), move)

    # --- move attribution -------------------------------------------------------------------------------------
    def _sharp(self, ticker: str, day: date) -> tuple[DayMove, list[Cause]] | None:
        tk = ticker.upper()
        m = day_move(self.store.get_prices([tk, MOVE_BENCHMARK], end=day), tk, day)
        if m is None or not m.sharp:
            return None
        return m, self._move_causes(tk, m.prev_day, day)

    def move_cell(self, ticker: str, day: date) -> str:
        """The short 异动 label for 总览 / 每日复盘, e.g. "个股 -5.7% · 有公告"; "—" on a quiet day."""
        found = self._sharp(ticker, day)
        return short_label(*found) if found else NO_MOVE

    def move_detail(self, ticker: str, day: date) -> str | None:
        """The full plain-sentence text with filing links (Markdown) for the stock page; None on a quiet day."""
        found = self._sharp(ticker, day)
        return describe(*found, links=True) if found else None

    def _move_causes(self, tk: str, prev: date, day: date) -> list[str]:
        # Form 4s are fetched for red-line stocks only: others simply have no insider cause
        insider = (
            self.store.get_insider(tk, prev - timedelta(days=30)) if tk in self.redline_tickers() else None
        )
        filings = self.store.get_filings([tk], since=prev, until=day)
        return move_causes(prev, day, self.store.get_earnings([tk]), filings, insider)

    def recent_moves(self, ticker: str, days: int = 30) -> pd.DataFrame:
        """Sharp moves over the stock's last `days` market days, newest first (columns date, move)."""
        tk = ticker.upper()
        prices = self.store.get_prices([tk, MOVE_BENCHMARK])
        own = sorted(set(prices.loc[prices["ticker"] == tk, "date"]))[-days:]
        rows = []
        for d in reversed(own):
            m = day_move(prices, tk, d)
            if m is not None and m.sharp:
                rows.append(
                    {"date": d, "move": describe(m, self._move_causes(tk, m.prev_day, d), links=True)}
                )
        return pd.DataFrame(rows, columns=["date", "move"])

    # --- quality check ----------------------------------------------------------------------------------------
    def quality(self, ticker: str) -> QualityView:
        """The eight fundamentals measures from stored SEC facts, or why there are none. Reference only."""
        tk = ticker.upper()
        facts = facts_by_item(self.store.get_facts(tk))
        if not facts:
            return QualityView(tk, [], None, None, self._facts_note(tk))
        used = [facts[i] for i in QUALITY_TTM_ITEMS if i in facts]
        newest = max(used, key=lambda f: f.period_end) if used else None
        return QualityView(
            tk,
            measures(facts),
            newest.period_end if newest else None,
            newest.form if newest else None,
            None,
        )

    def _quality_cell(self, tk: str) -> str:
        """The overview cell: e.g. "🟡 3/5"; no facts after a fetch → no SEC data; never fetched → "—"."""
        facts = facts_by_item(self.store.get_facts(tk))
        if facts:
            return quality_summary(measures(facts))
        return NO_SEC_QUALITY if self.store.last_ok_fetch(f"{tk} facts") else NO_QUALITY

    def universe(self) -> list[str]:
        """Every ticker with a stock page: held (largest first), valued, then watched."""
        held: list[str] = []
        if self.latest_day() is not None:
            h = self.holdings()
            if not h.empty:
                held = list(h.sort_values("market_value", ascending=False, na_position="last")["ticker"])
        tickers = [*held, *self.valuation_tickers(), *self.redline_tickers(), *self._watchlist()]
        return [t.upper() for t in dict.fromkeys(tickers)]

    def facts(self, ticker: str) -> tuple[pd.DataFrame | None, str | None]:
        """Latest SEC facts in plain words, or why there are none; works without (or with a broken) valuation file."""
        tk = ticker.upper()
        facts = facts_by_item(self.store.get_facts(tk))
        if not facts:
            return None, self._facts_note(tk)
        try:
            facts = fix_share_scale(
                load_valuation(valuation_path(Path(self.settings.research_dir), tk)), facts
            )
        except (
            ValueError,
            OSError,
            TypeError,
        ):  # no file, a bad file or no research folder: show them unscaled
            pass
        return facts_table(facts), None

    def changes(self, ticker: str) -> ChangesView:
        """What changed since the valuation file was written (local data only), for an update proposal."""
        view = self.valuation(ticker)
        vf, tk, today = view.file, ticker.upper(), self.today()
        since = briefing.base_date(vf)
        prices = self.store.get_prices([tk, *BENCHMARKS, *MARKET_SERIES])
        if vf.price is not None:
            then_price, then_date = vf.price.value, vf.price.date or since
        else:
            then_price, then_date = snapshot.close_on_or_before(prices, tk, since)
            then_price = None if then_date is None else then_price
        then = evaluate(vf, then_price, then_date, today)
        end = view.result.price_date if not view.result.price_from_file and view.result.price_date else today
        filings, notes = briefing.filings_since(self.store.get_filings([tk]), since, today)
        earnings, nxt = briefing.earnings_since(self.store.get_earnings([tk]), since, today)
        return ChangesView(
            file=vf,
            since=since,
            then=then,
            now=view.result,
            market=briefing.market_table(prices, tk, since, end),
            relative=briefing.relative_moves(prices, tk, since, end),
            filings=filings,
            filing_notes=notes,
            earnings=earnings,
            next_earnings=nxt,
            comparison=briefing.inputs_vs_facts(vf, view.raw_facts),
            reality=view.reality,
            facts_note=view.facts_note,
            redlines=(rl := self._redlines_file(tk))[0],
            redlines_error=rl[1],
            leads=self.store.get_leads(tk),
        )

    def filing_text(self, ticker: str, accession: str) -> tuple[Path, list[tuple[str, int]]]:
        """Readable text of a stored filing (main document + EX-99 exhibits), cached under data/filings/.

        Returns the file and (document type, characters) per part. Raises LookupError, in plain words, when the
        filing is not in the store or SEC is not configured.
        """
        tk = ticker.upper()
        path = self.settings.data_dir / "filings" / tk / f"{accession}.txt"
        if path.exists():
            return path, filing_text.parts_in(path.read_text(encoding="utf-8"))
        stored = self.store.get_filings([tk])
        row = stored[stored["accession"] == accession]
        if row.empty:
            raise LookupError(
                f"{accession} 不在 {tk} 已保存的申报文件中：先运行 python -m vibetrader.update，"
                f"再用 --changes 查看编号"
            )
        _, provider = self.events or default_event_providers(self.settings)
        if provider is None:
            raise LookupError(f"SEC 未配置：{self.sec_problem() or SEC_SETUP_MESSAGE}")
        form, cik = str(row["form"].iloc[0]), int(row["cik"].iloc[0])
        try:
            raw = provider.submission_text(cik, accession)
        except OSError as e:  # URLError, HTTPError (403/429/503) and timeouts are all OSErrors
            raise LookupError(f"无法从 SEC 下载 {accession}（{type(e).__name__}: {e}），稍后重试") from e
        docs = filing_text.split_submission(raw)
        keep = [(t, filing_text.html_to_text(b)) for t, b in docs if filing_text.wanted(t, form)]
        if not keep and docs:  # unusual layout: fall back to the first document
            keep = [(docs[0][0], filing_text.html_to_text(docs[0][1]))]
        if not keep:  # e.g. a throttle page instead of the filing: never cache it
            raise LookupError(f"SEC 返回的 {accession} 内容无法识别为申报文件，稍后重试")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(filing_text.join_parts(keep), encoding="utf-8")
        return path, [(t, len(text)) for t, text in keep]

    def _facts_note(self, ticker: str) -> str:
        """Why there are no SEC facts, in plain Chinese (shown in the report, briefing and page)."""
        st = self.store.fetch_status()
        row = st[st["ticker"] == f"{ticker} facts"]
        if not row.empty:
            if "no US-GAAP facts" in row["message"].iloc[0]:
                return f"{ticker} 没有 SEC 财报数据：外国公司按国际会计准则报送，本工具不读取。"
            if "not an SEC filer" in row["message"].iloc[0]:
                return f"{ticker} 没有 SEC 财报数据：它不是 SEC 申报公司（基金、外国发行人或代码有误）。"
            return f"{ticker} 的 SEC 财报数据获取失败，详见数据状态页。"
        if not self.sec_configured():
            return (
                f"还没有 {ticker} 的 SEC 财报数据：设置 SEC 联系人后，更新价格时会自动获取（见数据状态页）。"
            )
        return f"还没有 {ticker} 的 SEC 财报数据：在数据状态页点击更新价格。"

    def write_report(self, ticker: str, price: float | None = None) -> Path:
        view = self.valuation(ticker, price)
        day = self.today() if view.result.price_from_file else (view.result.price_date or self.today())
        name = f"{day}-whatif-{price:g}.md" if view.result.what_if else f"{day}-recompute.md"
        path = self._research(ticker) / "reports" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_report(view.file, view.result, view.raw_facts), encoding="utf-8")
        return path
