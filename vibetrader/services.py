"""The one API the UI calls. Returns DataFrames/dataclasses only, so a FastAPI layer can wrap it later."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd

from vibetrader.analysis import snapshot, technicals
from vibetrader.analysis.indicators import indicators
from vibetrader.config import (
    BENCHMARKS,
    MARKET_SERIES,
    Settings,
    load_user_settings,
    sec_contact,
    sec_setup_problem,
)
from vibetrader.importers.manual_csv import ManualCsvImporter, load_watchlist
from vibetrader.ledger.positions import adjust_for_splits, cash_as_of
from vibetrader.market import filing_text
from vibetrader.market.events import EarningsProvider, FilingsProvider, earnings_timing
from vibetrader.market.facts import facts_by_item
from vibetrader.market.provider import PriceProvider
from vibetrader.models import Trade
from vibetrader.store.sqlite import PriceStore
from vibetrader.update import (
    SEC_SETUP_MESSAGE,
    UpdateReport,
    default_event_providers,
    event_tickers,
    run_events_update,
    run_facts_update,
    run_update,
    tickers_to_update,
)
from vibetrader.valuation import briefing
from vibetrader.valuation.briefing import ChangesView
from vibetrader.valuation.engine import Check, ValuationResult, evaluate, fix_share_scale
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
    "close",
    "unrealized_pct",
    "band",
    "weighted",
    "weighted_vs_price",
    *NEXT_EARNINGS_COLUMNS,
]
WATCH_COLUMNS = [c for c in OVERVIEW_COLUMNS if c not in ("weight", "market_value", "unrealized_pct")]
BAD_FILE = "文件有误"
NO_VALUATION_FACTS = "只有建立了估值文件的股票才会获取 SEC 财报数据。"
FILING_VIEW_COLUMNS = ["filed", "ticker", "form", "description", "url", "accession"]
TRADE_COLUMNS = [
    "date",
    "action",
    "ticker",
    "shares",
    "price",
    "amount",
    "fees",
    "strategy",
    "account",
    "note",
]


@dataclass
class DailyReview:
    day: date
    account: dict | None
    trades: pd.DataFrame
    positions: pd.DataFrame
    benchmarks: dict[str, float]
    warnings: list[str]
    upcoming_earnings: pd.DataFrame  # held tickers reporting within EARNINGS_SOON_DAYS
    new_filings: pd.DataFrame  # filed since the previous market close


@dataclass
class Overview:
    """Every stock in one place: open positions by weight, plus watched / valued stocks not held."""

    day: date | None  # latest stored trading day
    account: dict | None  # snapshot.account_on for that day (None: no trades or prices)
    holdings: pd.DataFrame  # OVERVIEW_COLUMNS, weight descending
    watch: pd.DataFrame  # WATCH_COLUMNS, by ticker
    notes: list[str]  # plain-Chinese problems worth a look (bad valuation file, missing or old price)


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


def _trades_frame(trades: list[Trade]) -> pd.DataFrame:
    rows = [{k: v for k, v in asdict(t).items() if k in TRADE_COLUMNS} for t in trades]
    df = pd.DataFrame(rows, columns=TRADE_COLUMNS)
    df["action"] = df["action"].astype(str)
    return df


def _status_kind(name: str) -> str:
    """Classify a fetch-log row. "SEC filings" must be checked before the " filings" suffix."""
    if name == "SEC filings":
        return "setup"
    if name.endswith(" earnings"):
        return "earnings"
    if name.endswith(" facts"):
        return "facts"
    if name.endswith(" filings"):
        return "filings"
    return "prices"


class Service:
    def __init__(
        self,
        settings: Settings,
        provider: PriceProvider | None = None,
        today: Callable[[], date] = date.today,
        events: tuple[EarningsProvider, FilingsProvider | None] | None = None,
    ):
        self.settings = settings
        self.provider = provider
        self.today = today
        self.events = events  # None: Yahoo earnings + SEC filings when a contact is configured
        self.store = PriceStore(settings.db_path)

    # --- inputs -------------------------------------------------------------------------------------------
    def _raw_trades(self) -> list[Trade]:
        path = self.settings.trades_path
        return ManualCsvImporter().read(path) if path.exists() else []

    def _trades(self) -> list[Trade]:
        return adjust_for_splits(self._raw_trades(), self.store.get_splits())

    def _watchlist(self) -> list[str]:
        return load_watchlist(self.settings.watchlist_path)

    def _tracked(self) -> list[str]:
        """Watchlist plus stocks with a valuation file: all get prices and events."""
        return list(dict.fromkeys([*self._watchlist(), *self.valuation_tickers()]))

    # --- dates --------------------------------------------------------------------------------------------
    def trading_days(self) -> list[date]:
        days = self.store.get_prices([BENCHMARKS[0]])["date"]
        if days.empty:
            days = self.store.get_prices()["date"]
        return sorted(set(days))

    def latest_day(self) -> date | None:
        days = self.trading_days()
        return days[-1] if days else None

    def _as_of(self, as_of: date | None) -> date:
        return as_of or self.latest_day() or self.today()

    # --- views --------------------------------------------------------------------------------------------
    def account_history(self, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        trades = self._trades()
        if not trades:
            return pd.DataFrame(columns=snapshot.HISTORY_COLUMNS)
        start = start or min(t.date for t in trades)
        return snapshot.account_history(trades, self.store.get_prices(), start, self._as_of(end))

    def benchmark_prices(self, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        return self.store.get_prices(list(BENCHMARKS), start=start, end=end)

    def daily_review(self, day: date) -> DailyReview:
        trades = self._trades()
        prices = self.store.get_prices()
        account = snapshot.account_on(trades, prices, day) if trades else None

        positions = snapshot.positions_table(trades, prices, day)
        # positions fully sold since the previous close still contributed to the day's P&L
        sold_out = {
            tk: v
            for tk, v in snapshot.day_pnl(trades, prices, day).items()
            if tk not in set(positions["ticker"])
        }
        if sold_out:
            extra = pd.DataFrame(
                {"ticker": list(sold_out), "shares": 0.0, "day_pnl": list(sold_out.values())}
            )
            positions = pd.concat([positions.astype(object), extra], ignore_index=True)
            positions["day_pnl"] = positions["day_pnl"].astype(float)
        positions = positions.sort_values("day_pnl", ascending=False, na_position="last").reset_index(
            drop=True
        )
        warnings = []
        for p in positions.itertuples():
            if p.shares == 0:
                continue
            if p.price_date is None:
                warnings.append(f"{p.ticker} 在 {day} 及之前没有价格")
            elif p.stale:
                warnings.append(f"{p.ticker} 的最新价格是 {p.price_date} 的")

        # trades since the previous market close (so weekend-dated trades show on the next market day)
        _, prev = snapshot.market_days(prices, day)
        raw = [t for t in self._raw_trades() if (prev is None or t.date > prev) and t.date <= day]
        held = list(positions.loc[positions["shares"] != 0, "ticker"])
        upcoming = self.upcoming_earnings(as_of=day, tickers=held)
        new_filings = self.filings(
            self._event_tickers(), since=prev + timedelta(days=1) if prev else day, until=day
        )
        return DailyReview(
            day=day,
            account=account,
            trades=_trades_frame(raw),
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
        df = snapshot.positions_table(self._trades(), self.store.get_prices(), as_of)
        ind = pd.DataFrame(
            [{**indicators(self._closes(t, as_of)), **self._signals(t, as_of)} for t in df["ticker"]],
            index=df.index,
        )
        if df.empty:
            return df
        out = pd.concat([df, ind], axis=1)
        return out.merge(self.next_earnings(list(out["ticker"])), on="ticker", how="left")

    def allocation(self, by: Literal["ticker", "strategy"]) -> pd.DataFrame:
        as_of = self._as_of(None)
        h = self.holdings(as_of)
        if by == "strategy":
            labels = [s.split(", ")[0] if s else "(none)" for s in h["strategies"]]
        else:
            labels = list(h["ticker"])
        df = pd.DataFrame({"label": labels, "market_value": list(h["market_value"])})
        df = df.groupby("label", as_index=False, sort=False)["market_value"].sum(min_count=1)
        cash = pd.DataFrame({"label": ["Cash"], "market_value": [cash_as_of(self._trades(), as_of)]})
        df = pd.concat([df, cash], ignore_index=True)
        df["weight"] = df["market_value"] / df["market_value"].sum(skipna=False)
        return df

    def position_detail(self, ticker: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        prices = technicals.add_technicals(self.store.get_prices([ticker]))
        trades = _trades_frame([t for t in self._raw_trades() if t.ticker == ticker])
        return prices, trades

    def trades(
        self,
        start: date | None = None,
        end: date | None = None,
        ticker: str | None = None,
        strategy: str | None = None,
        account: str | None = None,
    ) -> pd.DataFrame:
        out = [
            t
            for t in self._raw_trades()
            if (start is None or t.date >= start)
            and (end is None or t.date <= end)
            and (ticker is None or t.ticker == ticker)
            and (strategy is None or t.strategy == strategy)
            and (account is None or t.account == account)
        ]
        return _trades_frame(out)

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
        return event_tickers(self._raw_trades(), self._tracked())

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
        if self.provider is None:
            from vibetrader.market.yahoo import YahooProvider

            self.provider = YahooProvider()
        today = self.today()
        starts = tickers_to_update(self._raw_trades(), self._tracked(), today)
        report = run_update(self.provider, self.store, starts, today, datetime.now())
        earnings, filings = self.events or default_event_providers(self.settings)
        events = run_events_update(
            earnings, filings, self.store, self._event_tickers(), today, datetime.now()
        )
        facts = run_facts_update(filings, self.store, self.valuation_tickers(), datetime.now())
        return UpdateReport(report.results + events.results + facts.results)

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
        )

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
    def _valuation_cells(self, tk: str) -> tuple[dict, str | None]:
        """Band, weighted value and its gap to the price for the overview; a note instead when the file is bad."""
        nan = float("nan")
        try:
            vf = load_valuation(valuation_path(Path(self.settings.research_dir), tk))
        except ValueError as e:  # ValuationError names the file and the field
            return {"band": BAD_FILE, "weighted": nan, "weighted_vs_price": nan}, f"{tk} 的估值文件有误：{e}"
        r, _ = self._evaluate(vf, tk)
        weighted = nan if r.weighted is None else r.weighted
        if r.price_from_file:  # no stored close: no gap next to a missing price; the band is the file price's
            band = f"{r.band}（按参数文件价格）" if r.band else r.band
            return {"band": band, "weighted": weighted, "weighted_vs_price": nan}, None
        gap = weighted / r.price - 1 if r.price and not math.isnan(weighted) else nan
        return {"band": r.band, "weighted": weighted, "weighted_vs_price": gap}, None

    def overview(self) -> Overview:
        """Open positions by weight and the other stocks the app knows, with their valuation at a glance."""
        day = self.latest_day()
        if day is None:
            return Overview(
                None, None, pd.DataFrame(columns=OVERVIEW_COLUMNS), pd.DataFrame(columns=WATCH_COLUMNS), []
            )
        trades = self._trades()
        prices = self.store.get_prices()
        account = snapshot.account_on(trades, prices, day) if trades else None
        notes: list[str] = []
        valued = self.valuation_tickers()
        cells = {}
        for tk in valued:
            cells[tk], note = self._valuation_cells(tk)
            if note:
                notes.append(note)
        empty = {"band": None, "weighted": float("nan"), "weighted_vs_price": float("nan")}

        h = self.holdings(day)
        rows = []
        for p in h.itertuples() if not h.empty else []:
            if p.price_date is None:
                notes.append(f"{p.ticker} 没有价格数据")
            elif p.stale:
                notes.append(f"{p.ticker} 的最新价格是 {p.price_date} 的")
            rows.append({**p._asdict(), **cells.get(p.ticker, empty)})
        holdings = pd.DataFrame(rows, columns=list(h.columns) + list(empty)) if rows else pd.DataFrame()
        holdings = (
            holdings.sort_values("market_value", ascending=False, na_position="last").reset_index(drop=True)
            if rows
            else pd.DataFrame(columns=OVERVIEW_COLUMNS)
        )

        held = set(holdings["ticker"])
        watch_rows = []
        for tk in sorted({*self._watchlist(), *valued} - held):
            close, pdate = snapshot.close_on_or_before(prices, tk, day)
            s = self._closes(tk, day)
            prev = s.iloc[-2] if len(s) >= 2 else float("nan")
            close = close if pdate is not None else float("nan")
            watch_rows.append(
                {
                    "ticker": tk,
                    "day_change_pct": close / prev - 1 if prev else float("nan"),
                    "close": close,
                    **cells.get(tk, empty),
                }
            )
        watch = pd.DataFrame(watch_rows, columns=["ticker", "day_change_pct", "close", *empty])
        watch = watch.merge(self.next_earnings(list(watch["ticker"])), on="ticker", how="left")
        return Overview(day, account, holdings[OVERVIEW_COLUMNS], watch[WATCH_COLUMNS], notes)

    def universe(self) -> list[str]:
        """Every ticker with a stock page: held by weight, valued, watched, then traded but closed."""
        held: list[str] = []
        if self.latest_day() is not None:
            h = self.holdings()
            if not h.empty:
                held = list(h.sort_values("market_value", ascending=False, na_position="last")["ticker"])
        traded = [t.ticker for t in self._raw_trades() if t.ticker]
        return [
            t.upper() for t in dict.fromkeys([*held, *self.valuation_tickers(), *self._watchlist(), *traded])
        ]

    def facts(self, ticker: str) -> tuple[pd.DataFrame | None, str | None]:
        """Latest SEC facts in plain words, or why there are none; works without (or with a broken) valuation file."""
        tk = ticker.upper()
        facts = facts_by_item(self.store.get_facts(tk))
        if not facts:
            return None, NO_VALUATION_FACTS if tk not in self.valuation_tickers() else self._facts_note(tk)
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
