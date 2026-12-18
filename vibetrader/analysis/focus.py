"""Focus list (今天要看的): what changed since the previous update (design:
docs/superpowers/specs/2026-12-18-focus-list-design.md).

Pure rules: live per-stock states against the previous market day's saved states. No I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from vibetrader.models import LineState, StockState

FOCUS_EARNINGS_DAYS = 7
TIMING_ZH = {"before open": "盘前", "after close": "盘后"}
GROUP_ZH = {"overheat": "过热", "thesis_broken": "论文"}
KIND_ZH = {
    "prices": "价格",
    "earnings": "财报日期",
    "filings": "申报文件",
    "facts": "财报数据",
    "insider": "内部人交易",
    "sentiment": "分析师数据",
    "supply": "流通量",
    "leads": "线索",
    "holders": "大股东申报",
    "institutions": "机构持仓",
}
HOLDER_NEWS_DAYS = 14  # a 13D/13G filed within this many days before the previous update is news
STANDING = 8  # earnings: shown while it applies, not a change


@dataclass(frozen=True)
class FocusItem:
    priority: int
    text: str


@dataclass(frozen=True)
class FocusEntry:
    ticker: str
    held: bool
    items: tuple[FocusItem, ...]

    @property
    def icon(self) -> str:
        p = min(i.priority for i in self.items)
        return "🔴" if p == 1 else "🟠" if p <= 3 else "🟡" if p <= 6 else "⚪"


def status_kind(name: str) -> str:
    """Classify a fetch-log row. "SEC filings" must be checked before the " filings" suffix."""
    if name == "SEC filings":
        return "setup"
    for kind in (
        "earnings",
        "facts",
        "insider",
        "sentiment",
        "supply",
        "leads",
        "holders",
        "institutions",
        "filings",
    ):
        if name.endswith(f" {kind}"):
            return kind
    return "prices"


def _line_items(before: tuple[LineState, ...], now: tuple[LineState, ...]) -> list[FocusItem]:
    old = {(x.group, x.text): x for x in before}
    out = []
    for x in now:
        q = f"「{x.text}」"
        b = old.get((x.group, x.text))
        if x.state == "hit" and (b is None or b.state != "hit"):
            out.append(FocusItem(1, f"{GROUP_ZH[x.group]}红线越线：{q}"))
        if b is None:
            continue  # a new or edited line is the owner's own change, unless it is already crossed
        if x.state == "near" and b.state != "near":
            text = f"红线从越线回到接近：{q}" if b.state == "hit" else f"{GROUP_ZH[x.group]}红线接近：{q}"
            out.append(FocusItem(4, text))
        elif x.state == "ok" and b.state in ("hit", "near"):
            out.append(FocusItem(4, f"红线解除：{q}"))
        elif x.state == "unknown" and b.state in ("hit", "near"):
            out.append(FocusItem(4, f"红线无法检查：{q}（缺少数据）"))
        more_leads = x.new_leads > b.new_leads
        if x.review_due and not b.review_due:
            extra = f"（有 {x.new_leads} 条新线索）" if more_leads else ""
            out.append(FocusItem(5, f"待复核：{q}{extra}"))
        elif more_leads:
            out.append(FocusItem(5, f"新线索：{q}（{x.new_leads} 条）"))
    return out


def _earnings_item(e: tuple[int, str] | None) -> FocusItem | None:
    if e is None:
        return None
    days, timing = e
    if days is None or days < 0 or days > FOCUS_EARNINGS_DAYS:
        return None
    zh = TIMING_ZH.get(timing)
    when = "今天" if days == 0 else f"{days} 天后"
    return FocusItem(STANDING, f"{when}发布财报" + (f"（{zh}）" if zh else ""))


def _changes(
    now: StockState, b: StockState | None, no_move: str, baseline_day: date | None = None
) -> list[FocusItem]:
    if b is None:
        return [FocusItem(7, "新加入总览")]
    out: list[FocusItem] = []
    if now.lines is None:
        if b.lines is not None:
            out.append(FocusItem(7, "红线文件有误"))
    elif not now.lines and b.lines:
        out.append(FocusItem(7, "红线文件已删除"))
    else:
        out += _line_items(b.lines or (), now.lines)
    if b.holder_alerts is not None:  # None: the previous update predates 机构持仓, so nothing counts as new
        known = {a.accession for a in b.holder_alerts}
        # Only filings filed shortly before the previous update count as news: a stock that starts being tracked,
        # or an SEC contact added later, parses months-old filings that must not read as today's events.
        since = baseline_day - timedelta(days=HOLDER_NEWS_DAYS) if baseline_day else None
        out += [
            FocusItem(5, a.text)
            for a in now.holder_alerts or ()
            if a.accession not in known and (since is None or a.filed is None or a.filed >= since)
        ]
    if now.held != b.held:
        out.append(FocusItem(7, "新买入" if now.held else "已不再持有"))
    elif now.review != b.review:
        out.append(FocusItem(2, f"建议 {b.review} → {now.review}"))
    if now.band != b.band:
        out.append(FocusItem(3, f"价格带 {b.band or '—'} → {now.band or '—'}"))
    if now.move != no_move:
        out.append(FocusItem(6, f"异动 {now.move}"))
    return out


def compare(
    live: list[StockState],
    baseline: list[StockState] | None,
    earnings: dict[str, tuple[int, str]],
    no_move: str = "—",
    baseline_day: date | None = None,
) -> list[FocusEntry]:
    """One entry per stock with something to say, most urgent first (held before watched at the same priority)."""
    old = {s.ticker: s for s in baseline} if baseline is not None else None
    entries = []
    for s in live:
        items = [] if old is None else _changes(s, old.get(s.ticker), no_move, baseline_day)
        e = _earnings_item(earnings.get(s.ticker))
        if e:
            items.append(e)
        if items:
            items.sort(key=lambda i: i.priority)  # stable: discovery order within a priority
            entries.append(FocusEntry(s.ticker, s.held, tuple(items)))
    if old is not None:
        live_tickers = {s.ticker for s in live}
        for t, s in old.items():
            if t not in live_tickers:
                entries.append(FocusEntry(t, s.held, (FocusItem(7, "不再出现在总览"),)))
    entries.sort(key=lambda e: (min(i.priority for i in e.items), not e.held, e.ticker))
    return entries


def data_problems(status: pd.DataFrame, tracked: set[str]) -> list[str]:
    """Failed fetches of the latest update for things still fetched, e.g. ["TEM 价格", "CRCL 线索"]."""
    if status.empty:
        return []
    at = pd.to_datetime(status["last_fetch_at"], errors="coerce")
    if at.isna().all():
        return []
    latest = at.max().date()
    out = []
    for name, when, ok in zip(status["ticker"], at, status["ok"], strict=True):
        if ok is not False or pd.isna(when) or when.date() != latest:
            continue
        kind = status_kind(name)
        if kind == "setup":
            out.append("SEC 联系人未设置")
            continue
        head = name.split(" ")[0]
        if head in tracked:
            out.append(f"{head} {KIND_ZH[kind]}")
    return out


def data_line(problems: list[str]) -> str | None:
    if not problems:
        return None
    return f"数据：{'、'.join(problems)}获取失败（见 数据状态）"
