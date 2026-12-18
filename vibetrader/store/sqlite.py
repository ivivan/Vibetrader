"""Local SQLite store for daily prices, splits and the fetch log."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from vibetrader.models import (
    EarningsEvent,
    Fact,
    Filing,
    HolderAlert,
    HolderFiling,
    InsiderTrade,
    InstitutionHolder,
    InstitutionSnapshot,
    LeadDoc,
    LineState,
    Sentiment,
    Split,
    StockState,
)

EARNINGS_COLUMNS = ["ticker", "when", "eps_estimate", "eps_reported", "surprise_pct"]
INSIDER_COLUMNS = [f for f in InsiderTrade.__dataclass_fields__]
FILING_COLUMNS = ["ticker", "cik", "accession", "form", "filed", "report_date", "items", "description", "url"]
PRICE_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS prices(ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL,
    volume REAL, PRIMARY KEY(ticker, date));
CREATE TABLE IF NOT EXISTS splits(ticker TEXT, date TEXT, ratio REAL, PRIMARY KEY(ticker, date));
CREATE TABLE IF NOT EXISTS earnings(ticker TEXT, ts TEXT, eps_estimate REAL, eps_reported REAL,
    surprise_pct REAL, PRIMARY KEY(ticker, ts));
CREATE TABLE IF NOT EXISTS filings(ticker TEXT, cik INTEGER, accession TEXT, form TEXT, filed TEXT,
    report_date TEXT, items TEXT, description TEXT, url TEXT, PRIMARY KEY(ticker, accession));
CREATE TABLE IF NOT EXISTS fetch_log(id INTEGER PRIMARY KEY, ticker TEXT, at TEXT, ok INTEGER, message TEXT);
CREATE TABLE IF NOT EXISTS facts(ticker TEXT, cik INTEGER, item TEXT, value REAL, period_end TEXT, form TEXT,
    accession TEXT, filed TEXT, tag TEXT, period_start TEXT, PRIMARY KEY(ticker, item));
CREATE TABLE IF NOT EXISTS insider_trades(ticker TEXT, accession TEXT, line INTEGER, filed TEXT, trade_date TEXT,
    owner TEXT, role TEXT, code TEXT, shares REAL, price REAL, planned INTEGER, PRIMARY KEY(accession, line));
CREATE TABLE IF NOT EXISTS insider_parsed(accession TEXT, ticker TEXT, at TEXT, PRIMARY KEY(accession, ticker));
CREATE TABLE IF NOT EXISTS sentiment(ticker TEXT, date TEXT, target_mean REAL, target_high REAL, target_low REAL,
    analysts INTEGER, short_pct REAL, short_date TEXT, revisions_up INTEGER, revisions_down INTEGER,
    eps_now REAL, eps_30d REAL, PRIMARY KEY(ticker, date));
CREATE TABLE IF NOT EXISTS leads(ticker TEXT, line TEXT, number TEXT, date TEXT, type TEXT, agencies TEXT,
    title TEXT, abstract TEXT, url TEXT, found TEXT, PRIMARY KEY(ticker, line, number));
CREATE TABLE IF NOT EXISTS holder_filings(ticker TEXT, accession TEXT, form TEXT, filed TEXT, event_date TEXT,
    filer TEXT, shares REAL, percent REAL, parsed INTEGER, url TEXT, at TEXT, issuer_cik INTEGER, other_issuer INTEGER,
    PRIMARY KEY(accession, ticker));
CREATE TABLE IF NOT EXISTS institution_snapshots(ticker TEXT, date TEXT, inst_pct REAL, inst_count INTEGER,
    PRIMARY KEY(ticker, date));
CREATE TABLE IF NOT EXISTS institution_holders(ticker TEXT, date TEXT, rank INTEGER, name TEXT, reported TEXT,
    pct_held REAL, shares REAL, pct_change REAL, PRIMARY KEY(ticker, date, rank));
CREATE TABLE IF NOT EXISTS series(name TEXT, date TEXT, value REAL, PRIMARY KEY(name, date));
CREATE TABLE IF NOT EXISTS account_snapshots(date TEXT PRIMARY KEY, total REAL, cash REAL, invested REAL);
CREATE TABLE IF NOT EXISTS focus_snapshots(date TEXT, ticker TEXT, held INTEGER, close REAL, band TEXT,
    weighted REAL, review TEXT, move TEXT, lines TEXT, holder_alerts TEXT, PRIMARY KEY(date, ticker));
"""


class PriceStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            # Upgrade: filings were first keyed by accession alone, so share classes sharing a CIK
            # (GOOGL/GOOG) overwrote each other. Filings are re-fetchable, so drop and recreate.
            row = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='filings'").fetchone()
            if row and "accession TEXT PRIMARY KEY" in row[0]:
                c.execute("DROP TABLE filings")
            # Upgrade: parsed Form 4s were keyed by accession alone, so a filing listed under two of our tickers
            # was re-downloaded on every run. Keep the marks.
            row = c.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='insider_parsed'"
            ).fetchone()
            old_parsed = bool(row and "accession TEXT PRIMARY KEY" in row[0])
            if old_parsed:
                c.execute("ALTER TABLE insider_parsed RENAME TO insider_parsed_old")
            c.executescript(_SCHEMA)
            if old_parsed:
                c.execute(
                    "INSERT OR IGNORE INTO insider_parsed SELECT accession, ticker, at FROM insider_parsed_old"
                )
                c.execute("DROP TABLE insider_parsed_old")
            # Upgrade: holder filings gained the issuer check; rows saved without it are read again once.
            have = {r[1] for r in c.execute("PRAGMA table_info(holder_filings)")}
            if "other_issuer" not in have:
                c.execute("ALTER TABLE holder_filings ADD COLUMN issuer_cik INTEGER")
                c.execute("ALTER TABLE holder_filings ADD COLUMN other_issuer INTEGER")
                c.execute("DELETE FROM holder_filings")
            # Upgrade: focus snapshots gained the big-holder alerts known that day (NULL = before 机构持仓).
            have = {r[1] for r in c.execute("PRAGMA table_info(focus_snapshots)")}
            if "holder_alerts" not in have:
                c.execute("ALTER TABLE focus_snapshots ADD COLUMN holder_alerts TEXT")
            # Upgrade: sentiment rows gained next year's average EPS estimate (today, 30 days ago).
            have = {r[1] for r in c.execute("PRAGMA table_info(sentiment)")}
            for col in ("eps_now", "eps_30d"):
                if col not in have:
                    c.execute(f"ALTER TABLE sentiment ADD COLUMN {col} REAL")

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _rows(ticker: str, bars: pd.DataFrame):
        for r in bars.itertuples(index=False):
            yield (ticker, r.date.isoformat(), r.open, r.high, r.low, r.close, r.volume)

    def upsert_prices(self, ticker: str, bars: pd.DataFrame) -> int:
        rows = list(self._rows(ticker, bars))
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def replace_prices(self, ticker: str, bars: pd.DataFrame) -> int:
        rows = list(self._rows(ticker, bars))
        with self._conn() as c:
            c.execute("DELETE FROM prices WHERE ticker = ?", (ticker,))
            c.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def get_prices(
        self, tickers: list[str] | None = None, start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        sql, args = "SELECT * FROM prices WHERE 1=1", []
        if tickers is not None:
            sql += f" AND ticker IN ({','.join('?' * len(tickers))})"
            args += list(tickers)
        if start is not None:
            sql += " AND date >= ?"
            args.append(start.isoformat())
        if end is not None:
            sql += " AND date <= ?"
            args.append(end.isoformat())
        sql += " ORDER BY ticker, date"
        with self._conn() as c:
            df = pd.read_sql_query(sql, c, params=args)
        df = df.reindex(columns=PRICE_COLUMNS)
        df["date"] = [date.fromisoformat(d) for d in df["date"]]
        return df

    def replace_history(self, ticker: str, bars: pd.DataFrame, splits: list[Split]) -> int:
        """Replace all prices for ticker and record splits in one transaction (all or nothing)."""
        rows = list(self._rows(ticker, bars))
        with self._conn() as c:
            c.execute("DELETE FROM prices WHERE ticker = ?", (ticker,))
            c.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?)", rows)
            c.executemany(
                "INSERT OR REPLACE INTO splits VALUES (?,?,?)",
                [(s.ticker, s.date.isoformat(), s.ratio) for s in splits],
            )
        return len(rows)

    def first_date(self, ticker: str) -> date | None:
        with self._conn() as c:
            (d,) = c.execute("SELECT MIN(date) FROM prices WHERE ticker = ?", (ticker,)).fetchone()
        return date.fromisoformat(d) if d else None

    def last_date(self, ticker: str) -> date | None:
        with self._conn() as c:
            (d,) = c.execute("SELECT MAX(date) FROM prices WHERE ticker = ?", (ticker,)).fetchone()
        return date.fromisoformat(d) if d else None

    def save_account_snapshot(self, day: date, total: float, cash: float, invested: float) -> None:
        """The account's value on a market day (one row per day; a later save that day replaces it)."""
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO account_snapshots VALUES (?,?,?,?)",
                (day.isoformat(), total, cash, invested),
            )

    def save_focus_snapshot(self, day: date, rows: list[StockState]) -> None:
        """What the app said about every stock on a market day; a later save that day replaces the whole day."""

        def num(v: float | None) -> float | None:
            return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)

        def lines(ls: tuple[LineState, ...] | None) -> str | None:
            if ls is None:
                return None
            return json.dumps(
                [
                    {
                        "group": x.group,
                        "text": x.text,
                        "state": x.state,
                        "review_due": x.review_due,
                        "new_leads": x.new_leads,
                    }
                    for x in ls
                ],
                ensure_ascii=False,
            )

        def alerts(xs) -> str | None:
            if xs is None:
                return None
            return json.dumps(
                [
                    {
                        "accession": a.accession,
                        "text": a.text,
                        "filed": a.filed.isoformat() if a.filed else None,
                    }
                    for a in xs
                ],
                ensure_ascii=False,
            )

        with self._conn() as c:
            c.execute("DELETE FROM focus_snapshots WHERE date = ?", (day.isoformat(),))
            c.executemany(
                "INSERT INTO focus_snapshots VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        day.isoformat(),
                        r.ticker,
                        int(r.held),
                        num(r.close),
                        r.band,
                        num(r.weighted),
                        r.review,
                        r.move,
                        lines(r.lines),
                        alerts(r.holder_alerts),
                    )
                    for r in rows
                ],
            )

    def focus_snapshot_before(self, day: date) -> tuple[date, list[StockState]] | None:
        """The newest saved day strictly before `day`, with its rows by ticker; None when there is none."""
        with self._conn() as c:
            (d,) = c.execute(
                "SELECT MAX(date) FROM focus_snapshots WHERE date < ?", (day.isoformat(),)
            ).fetchone()
            if d is None:
                return None
            rows = c.execute(
                "SELECT ticker, held, close, band, weighted, review, move, lines, holder_alerts FROM focus_snapshots"
                " WHERE date = ? ORDER BY ticker",
                (d,),
            ).fetchall()

        def lines(text: str | None) -> tuple[LineState, ...] | None:
            if text is None:
                return None
            return tuple(LineState(**x) for x in json.loads(text))

        def alerts(text: str | None) -> tuple[HolderAlert, ...] | None:
            if text is None:
                return None
            return tuple(
                HolderAlert(
                    x["accession"], x["text"], date.fromisoformat(x["filed"]) if x.get("filed") else None
                )
                for x in json.loads(text)
            )

        return date.fromisoformat(d), [
            StockState(t, bool(h), cl, b, w, rv, mv, lines(ls), alerts(ha))
            for t, h, cl, b, w, rv, mv, ls, ha in rows
        ]

    def focus_snapshots(self) -> pd.DataFrame:
        """Every saved row (for strategy review B); `lines` stays JSON text."""
        with self._conn() as c:
            df = pd.read_sql_query("SELECT * FROM focus_snapshots ORDER BY date, ticker", c)
        df["date"] = [date.fromisoformat(d) for d in df["date"]]
        return df

    def account_snapshots(self) -> pd.DataFrame:
        with self._conn() as c:
            rows = c.execute(
                "SELECT date, total, cash, invested FROM account_snapshots ORDER BY date"
            ).fetchall()
        df = pd.DataFrame(rows, columns=["date", "total", "cash", "invested"])
        df["date"] = [date.fromisoformat(d) for d in df["date"]]
        return df

    def upsert_splits(self, splits: list[Split]) -> None:
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO splits VALUES (?,?,?)",
                [(s.ticker, s.date.isoformat(), s.ratio) for s in splits],
            )

    def get_splits(self, ticker: str | None = None) -> list[Split]:
        sql, args = "SELECT ticker, date, ratio FROM splits", []
        if ticker is not None:
            sql += " WHERE ticker = ?"
            args.append(ticker)
        with self._conn() as c:
            rows = c.execute(sql + " ORDER BY ticker, date", args).fetchall()
        return [Split(t, date.fromisoformat(d), r) for t, d, r in rows]

    @staticmethod
    def _tickers_clause(tickers: list[str] | None, args: list) -> str:
        if tickers is None:
            return ""
        args += list(tickers)
        return f" AND ticker IN ({','.join('?' * len(tickers))})"

    def replace_earnings(self, ticker: str, events: list[EarningsEvent]) -> None:
        """Replace a ticker's earnings rows: companies move dates, so stale future rows must go."""
        with self._conn() as c:
            c.execute("DELETE FROM earnings WHERE ticker = ?", (ticker,))
            c.executemany(
                "INSERT OR REPLACE INTO earnings VALUES (?,?,?,?,?)",
                [
                    (e.ticker, e.when.isoformat(), e.eps_estimate, e.eps_reported, e.surprise_pct)
                    for e in events
                ],
            )

    def get_earnings(self, tickers: list[str] | None = None) -> pd.DataFrame:
        args: list = []
        sql = "SELECT ticker, ts AS 'when', eps_estimate, eps_reported, surprise_pct FROM earnings WHERE 1=1"
        sql += self._tickers_clause(tickers, args) + " ORDER BY ticker, ts"
        with self._conn() as c:
            df = pd.read_sql_query(sql, c, params=args)
        df["when"] = pd.Series([datetime.fromisoformat(v) for v in df["when"]], dtype=object)
        return df.reindex(columns=EARNINGS_COLUMNS)

    def upsert_filings(self, filings: list[Filing]) -> None:
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO filings VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        f.ticker,
                        f.cik,
                        f.accession,
                        f.form,
                        f.filed.isoformat(),
                        f.report_date.isoformat() if f.report_date else None,
                        f.items,
                        f.description,
                        f.url,
                    )
                    for f in filings
                ],
            )

    def get_filings(
        self, tickers: list[str] | None = None, since: date | None = None, until: date | None = None
    ) -> pd.DataFrame:
        args: list = []
        sql = "SELECT * FROM filings WHERE 1=1" + self._tickers_clause(tickers, args)
        if since is not None:
            sql += " AND filed >= ?"
            args.append(since.isoformat())
        if until is not None:
            sql += " AND filed <= ?"
            args.append(until.isoformat())
        with self._conn() as c:
            df = pd.read_sql_query(sql + " ORDER BY filed DESC, accession DESC", c, params=args)
        df = df.reindex(columns=FILING_COLUMNS)
        df["filed"] = [date.fromisoformat(d) for d in df["filed"]]
        df["report_date"] = [date.fromisoformat(d) if isinstance(d, str) else None for d in df["report_date"]]
        return df

    def log_fetch(self, ticker: str, ok: bool, message: str, at: datetime) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO fetch_log(ticker, at, ok, message) VALUES (?,?,?,?)",
                (ticker, at.isoformat(timespec="seconds"), int(ok), message),
            )

    def replace_facts(self, ticker: str, facts: list[Fact]) -> None:
        """A fetch returns the latest value of every item, so it replaces the ticker's previous set."""
        with self._conn() as c:
            c.execute("DELETE FROM facts WHERE ticker = ?", (ticker,))
            c.executemany(
                "INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        f.ticker,
                        f.cik,
                        f.item,
                        f.value,
                        f.period_end.isoformat(),
                        f.form,
                        f.accession,
                        f.filed.isoformat() if f.filed else None,
                        f.tag,
                        f.period_start.isoformat() if f.period_start else None,
                    )
                    for f in facts
                ],
            )

    def get_facts(self, ticker: str) -> list[Fact]:
        def day(s):
            return date.fromisoformat(s) if s else None

        with self._conn() as c:
            rows = c.execute(
                "SELECT ticker, cik, item, value, period_end, form, accession, filed, tag, period_start"
                " FROM facts WHERE ticker = ? ORDER BY item",
                (ticker,),
            ).fetchall()
        return [
            Fact(t, cik, i, v, day(pe), fm, a, day(fd), tg, day(ps))
            for t, cik, i, v, pe, fm, a, fd, tg, ps in rows
        ]

    def save_insider(self, accession: str, ticker: str, trades: list[InsiderTrade], at: datetime) -> None:
        """Store a parsed Form 4 and mark it parsed (also when it had no trades), so it is downloaded once."""
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO insider_trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        t.ticker,
                        t.accession,
                        t.line,
                        t.filed.isoformat(),
                        t.trade_date.isoformat(),
                        t.owner,
                        t.role,
                        t.code,
                        t.shares,
                        t.price,
                        None if t.planned is None else int(t.planned),
                    )
                    for t in trades
                ],
            )
            c.execute(
                "INSERT OR REPLACE INTO insider_parsed VALUES (?,?,?)",
                (accession, ticker, at.isoformat(timespec="seconds")),
            )

    def save_holder_filing(self, f: HolderFiling, at: datetime) -> None:
        """A parsed (or unreadable) 13D/13G, kept so it is downloaded once."""
        iso = lambda d: None if d is None else d.isoformat()
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO holder_filings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f.ticker,
                    f.accession,
                    f.form,
                    f.filed.isoformat(),
                    iso(f.event_date),
                    f.filer,
                    f.shares,
                    f.percent,
                    int(f.parsed),
                    f.url,
                    at.isoformat(timespec="seconds"),
                    f.issuer_cik,
                    int(f.other_issuer),
                ),
            )

    def parsed_holder_accessions(self, ticker: str) -> set[str]:
        with self._conn() as c:
            return {
                a for (a,) in c.execute("SELECT accession FROM holder_filings WHERE ticker = ?", (ticker,))
            }

    def holder_filings(self, ticker: str) -> list[HolderFiling]:
        """Oldest first, by event date (the filing date when the event date is unknown), then accession."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT ticker, accession, form, filed, event_date, filer, shares, percent, parsed, url"
                " FROM holder_filings WHERE ticker = ? AND NOT COALESCE(other_issuer, 0)",
                (ticker,),
            ).fetchall()
        out = [
            HolderFiling(
                t,
                a,
                fm,
                date.fromisoformat(fd),
                date.fromisoformat(ev) if ev else None,
                fl,
                sh,
                pc,
                bool(ok),
                url or "",
            )
            for t, a, fm, fd, ev, fl, sh, pc, ok, url in rows
        ]
        return sorted(out, key=lambda f: (f.event_date or f.filed, f.filed, f.accession))

    def save_institutions(self, s: InstitutionSnapshot) -> None:
        """One snapshot per stock and day; a re-run on the same day replaces it."""
        iso = lambda d: None if d is None else d.isoformat()
        day = s.date.isoformat()
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO institution_snapshots VALUES (?,?,?,?)",
                (s.ticker, day, s.inst_pct, s.inst_count),
            )
            c.execute("DELETE FROM institution_holders WHERE ticker = ? AND date = ?", (s.ticker, day))
            c.executemany(
                "INSERT INTO institution_holders VALUES (?,?,?,?,?,?,?,?)",
                [
                    (s.ticker, day, i, h.name, iso(h.reported), h.pct_held, h.shares, h.pct_change)
                    for i, h in enumerate(s.holders)
                ],
            )

    def latest_institutions(self, ticker: str) -> InstitutionSnapshot | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT date, inst_pct, inst_count FROM institution_snapshots WHERE ticker = ? ORDER BY date DESC LIMIT 1",
                (ticker,),
            ).fetchone()
            if row is None:
                return None
            day, pct, count = row
            holders = c.execute(
                "SELECT name, reported, pct_held, shares, pct_change FROM institution_holders"
                " WHERE ticker = ? AND date = ? ORDER BY rank",
                (ticker, day),
            ).fetchall()
        return InstitutionSnapshot(
            ticker,
            date.fromisoformat(day),
            pct,
            count,
            tuple(
                InstitutionHolder(n, date.fromisoformat(r) if r else None, p, sh, ch)
                for n, r, p, sh, ch in holders
            ),
        )

    def parsed_insider(self, ticker: str) -> set[str]:
        with self._conn() as c:
            return {
                a for (a,) in c.execute("SELECT accession FROM insider_parsed WHERE ticker = ?", (ticker,))
            }

    def save_sentiment(self, s: Sentiment) -> None:
        """One row per stock and day; a re-run on the same day replaces it."""
        iso = lambda d: None if d is None else d.isoformat()
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO sentiment(ticker, date, target_mean, target_high, target_low, analysts, "
                "short_pct, short_date, revisions_up, revisions_down, eps_now, eps_30d) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    s.ticker,
                    s.date.isoformat(),
                    s.target_mean,
                    s.target_high,
                    s.target_low,
                    s.analysts,
                    s.short_pct,
                    iso(s.short_date),
                    s.revisions_up,
                    s.revisions_down,
                    s.eps_now,
                    s.eps_30d,
                ),
            )

    def latest_sentiment(self, ticker: str) -> Sentiment | None:
        with self._conn() as c:
            r = c.execute(
                "SELECT ticker, date, target_mean, target_high, target_low, analysts, short_pct, short_date, "
                "revisions_up, revisions_down, eps_now, eps_30d FROM sentiment WHERE ticker = ? "
                "ORDER BY date DESC LIMIT 1",
                (ticker,),
            ).fetchone()
        if r is None:
            return None
        day = lambda v: None if v is None else date.fromisoformat(v)
        return Sentiment(
            r[0], date.fromisoformat(r[1]), r[2], r[3], r[4], r[5], r[6], day(r[7]), r[8], r[9], r[10], r[11]
        )

    def save_leads(self, ticker: str, line: str, docs: list[LeadDoc], found: date | None = None) -> None:
        """Keyed by (ticker, line text, document number): a document seen again updates its details but keeps the
        date it was first fetched (`found`, default each doc's own)."""
        with self._conn() as c:
            c.executemany(
                "INSERT INTO leads VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ticker, line, number) DO UPDATE SET "
                "date = excluded.date, type = excluded.type, agencies = excluded.agencies, title = excluded.title, "
                "abstract = excluded.abstract, url = excluded.url",
                [
                    (
                        ticker,
                        line,
                        d.number,
                        d.date.isoformat(),
                        d.type,
                        d.agencies,
                        d.title,
                        d.abstract,
                        d.url,
                        None if (found or d.found) is None else (found or d.found).isoformat(),
                    )
                    for d in docs
                ],
            )

    def get_leads(self, ticker: str) -> dict[str, list[LeadDoc]]:
        """Line text → stored documents, newest first."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT line, number, date, type, agencies, title, abstract, url, found FROM leads WHERE ticker = ? "
                "ORDER BY date DESC, number DESC",
                (ticker,),
            ).fetchall()
        out: dict[str, list[LeadDoc]] = {}
        for line, number, d, kind, agencies, title, abstract, url, found in rows:
            when = None if found is None else date.fromisoformat(found)
            out.setdefault(line, []).append(
                LeadDoc(number, date.fromisoformat(d), kind, agencies, title, abstract, url, when)
            )
        return out

    def latest_lead_date(self, ticker: str, line: str) -> date | None:
        with self._conn() as c:
            (d,) = c.execute(
                "SELECT MAX(date) FROM leads WHERE ticker = ? AND line = ?", (ticker, line)
            ).fetchone()
        return None if d is None else date.fromisoformat(d)

    def save_series(self, name: str, points: list[tuple[date, float]]) -> None:
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO series VALUES (?,?,?)", [(name, d.isoformat(), v) for d, v in points]
            )

    def get_series(self, name: str) -> pd.Series:
        """A named daily series (e.g. "USDC supply"), oldest first, indexed by date; empty when absent."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT date, value FROM series WHERE name = ? ORDER BY date", (name,)
            ).fetchall()
        return pd.Series([v for _, v in rows], index=[date.fromisoformat(d) for d, _ in rows], dtype=float)

    def get_insider(self, ticker: str, since: date) -> pd.DataFrame:
        """Trades on or after `since`, oldest first. An amendment (4/A) repeats the original's rows: a row with the
        same owner, date, code, shares and price as a row of a newer 4/A is dropped. Identical rows within one
        filing, or in two ordinary Form 4s, are separate trades and all kept."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM insider_trades WHERE ticker = ? AND trade_date >= ?"
                " ORDER BY filed DESC, accession DESC, line",
                (ticker, since.isoformat()),
            ).fetchall()
            amendments = {
                a
                for (a,) in c.execute(
                    "SELECT accession FROM filings WHERE ticker = ? AND form = '4/A'", (ticker,)
                )
            }
        seen: dict[tuple, str] = {}  # key → the 4/A accession that carries it
        out = []
        for r in rows:
            t = InsiderTrade(
                r[0],
                r[1],
                r[2],
                date.fromisoformat(r[3]),
                date.fromisoformat(r[4]),
                r[5],
                r[6],
                r[7],
                r[8],
                r[9],
                None if r[10] is None else bool(r[10]),
            )
            key = (t.owner, t.trade_date, t.code, t.shares, t.price)
            if key in seen and seen[key] != t.accession:
                continue  # repeated by a newer amendment
            if t.accession in amendments:
                seen.setdefault(key, t.accession)
            out.append(t)
        df = pd.DataFrame([vars(t) for t in out], columns=INSIDER_COLUMNS)
        df["planned"] = df["planned"].astype(object)
        return df.sort_values(["trade_date", "accession", "line"]).reset_index(drop=True)

    def last_ok_fetch(self, name: str) -> datetime | None:
        """When the fetch-log entry `name` (e.g. "RKLB facts") last succeeded."""
        with self._conn() as c:
            (at,) = c.execute("SELECT MAX(at) FROM fetch_log WHERE ticker = ? AND ok = 1", (name,)).fetchone()
        return datetime.fromisoformat(at) if at else None

    def fetch_status(self) -> pd.DataFrame:
        sql = """
        WITH t AS (SELECT ticker FROM prices UNION SELECT ticker FROM fetch_log),
             last AS (SELECT ticker, MAX(id) AS id FROM fetch_log GROUP BY ticker)
        SELECT t.ticker,
               (SELECT MAX(date) FROM prices p WHERE p.ticker = t.ticker) AS last_date,
               f.at AS last_fetch_at, f.ok AS ok, f.message AS message
        FROM t LEFT JOIN last ON last.ticker = t.ticker LEFT JOIN fetch_log f ON f.id = last.id
        ORDER BY t.ticker
        """
        with self._conn() as c:
            df = pd.read_sql_query(sql, c)
        df["last_date"] = [date.fromisoformat(d) if isinstance(d, str) else None for d in df["last_date"]]
        df["ok"] = df["ok"].map(lambda v: None if pd.isna(v) else bool(v)).astype(object)
        return df
