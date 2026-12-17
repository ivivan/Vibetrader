"""SEC XBRL company facts (data.sec.gov/api/xbrl/companyfacts) → the latest value of each item we use."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import date, timedelta

from vibetrader.models import Fact

FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A"}
# Raise when parse_company_facts gains items: stores without the current marker refetch once (update._facts_due).
# 1: quality-check items (income items, share count five years back).
FACTS_VERSION = 2

# item → candidate tag groups; a group's first tag is the main one, the rest (same period) are added to it
INSTANT = {
    "cash": [
        ["CashAndCashEquivalentsAtCarryingValue"],
        ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    ],
    "short_term_investments": [
        ["ShortTermInvestments"],
        ["AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
        ["MarketableSecuritiesCurrent"],
    ],
    "debt": [
        ["LongTermDebt"],
        ["LongTermDebtNoncurrent", "LongTermDebtCurrent"],
        ["ConvertibleDebtNoncurrent", "ConvertibleDebtCurrent"],
        ["ConvertibleNotesPayable", "ConvertibleNotesPayableCurrent"],
    ],
    "minority_interest": [["MinorityInterest"]],
    "stockholders_equity": [
        ["StockholdersEquity"],
        ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    ],
}
# "Revenues" is the total line; contract revenue leaves out e.g. interest earned on reserves, so the total wins a tie
REVENUE_TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]
# 12-month cash-flow items (for the valuation's cash-flow check); fallback tags as for revenue.
# Some filers (e.g. Bloom Energy) leave the cash-flow stock-pay line out of companyfacts; the equity
# statement's stock-pay amount is the same expense (within capitalised amounts).
CASH_FLOW_TTM = {
    "operating_cash_flow_ttm": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex_ttm": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "sbc_ttm": [
        "ShareBasedCompensation",
        "AdjustmentsToAdditionalPaidInCapitalShareBasedCompensationStockOptionsRequisiteServicePeriodRecognition",
    ],
}
# 12-month income items (for the quality check); fallback tags as for revenue
INCOME_TTM = {
    "gross_profit_ttm": ["GrossProfit"],
    "cost_of_revenue_ttm": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "operating_income_ttm": ["OperatingIncomeLoss"],
    "net_income_ttm": ["NetIncomeLoss"],
    "interest_expense_ttm": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
}
QUARTER_DAYS = range(80, 101)
YEAR_DAYS = range(350, 381)


def _day(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _rows(doc: dict, taxonomy: str, tag: str, unit: str) -> list[dict]:
    """Periodic-report rows for a tag, deduplicated by period (latest filing wins)."""
    rows = doc.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).get(unit, [])
    best: dict[tuple, dict] = {}
    for r in rows:
        if r.get("form") not in FORMS or r.get("val") is None or not r.get("end"):
            continue
        key = (r.get("start"), r["end"])
        if key not in best or r.get("filed", "") > best[key].get("filed", ""):
            best[key] = r
    return list(best.values())


def _days(r: dict) -> int:
    return (_day(r["end"]) - _day(r["start"])).days + 1


def _fact(ticker: str, cik: int, item: str, value: float, r: dict, tag: str, start: bool = False) -> Fact:
    return Fact(
        ticker,
        cik,
        item,
        float(value),
        _day(r["end"]),
        r["form"],
        r.get("accn", ""),
        _day(r.get("filed")),
        tag,
        _day(r.get("start")) if start else None,
    )


def _newest(candidates: Iterable[Fact | None]) -> Fact | None:
    """Most recent period across tag fallbacks; on a tie the earlier (preferred) tag wins."""
    best = None
    for f in candidates:
        if f is not None and (best is None or f.period_end > best.period_end):
            best = f
    return best


def _pick(item: str, candidates: list[Fact | None]) -> Fact | None:
    """Newest period wins. For debt, groups on the same date can cover different instruments (a "total" tag
    that is smaller than a convertible-notes tag): take the largest, so debt is never understated."""
    newest = _newest(candidates)
    if newest is None or item != "debt":
        return newest
    same = [f for f in candidates if f is not None and f.period_end == newest.period_end]
    return max(same, key=lambda f: f.value)


def _instant(doc: dict, ticker: str, cik: int, item: str, group: list[str]) -> Fact | None:
    main = [r for r in _rows(doc, "us-gaap", group[0], "USD") if not r.get("start")]
    if not main:
        return None
    r = max(main, key=lambda x: (x["end"], x.get("filed", "")))
    value, used = r["val"], [group[0]]
    for extra in group[1:]:
        same = [x for x in _rows(doc, "us-gaap", extra, "USD") if not x.get("start") and x["end"] == r["end"]]
        if same:
            value += same[0]["val"]
            used.append(extra)
    return _fact(ticker, cik, item, value, r, " + ".join(used))  # only tags actually found


def _shares_outstanding(doc: dict, ticker: str, cik: int) -> Fact | None:
    rows = doc.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
    rows = [r for r in rows.get("units", {}).get("shares", []) if r.get("form") in FORMS and r.get("val")]
    if not rows:
        return None
    latest = max(rows, key=lambda x: (x["end"], x.get("filed", "")))
    classes = [r for r in rows if r["end"] == latest["end"] and r.get("accn") == latest.get("accn")]
    total = sum(r["val"] for r in classes)  # one cover-page row per share class
    return _fact(ticker, cik, "shares_outstanding", total, latest, "dei:EntityCommonStockSharesOutstanding")


def _latest_quarter(doc: dict, ticker: str, cik: int, item: str, tag: str, unit: str) -> Fact | None:
    rows = [r for r in _rows(doc, "us-gaap", tag, unit) if r.get("start") and _days(r) in QUARTER_DAYS]
    if not rows:
        return None
    r = max(rows, key=lambda x: x["end"])
    return _fact(ticker, cik, item, r["val"], r, tag, start=True)


def _ttm(doc: dict, ticker: str, cik: int, tag: str, item: str = "revenue_ttm") -> Fact | None:
    """Last 12 months = latest fiscal year + this year to date − the same span a year earlier."""
    rows = [r for r in _rows(doc, "us-gaap", tag, "USD") if r.get("start")]
    annual = [r for r in rows if _days(r) in YEAR_DAYS]
    if not annual:
        return None
    fy = max(annual, key=lambda x: x["end"])
    fy_start, fy_end = _day(fy["start"]), _day(fy["end"])
    ytd = [r for r in rows if _day(r["start"]) == fy_end + timedelta(days=1) and _days(r) < YEAR_DAYS.start]
    if ytd:
        cur = max(ytd, key=lambda x: x["end"])
        target = _day(cur["end"]) - timedelta(days=365)
        prior = [
            r
            for r in rows
            if abs((_day(r["start"]) - fy_start).days) <= 7 and abs((_day(r["end"]) - target).days) <= 7
        ]
        if prior:
            return _fact(ticker, cik, item, fy["val"] + cur["val"] - prior[0]["val"], cur, tag)
    return _fact(ticker, cik, item, fy["val"], fy, tag)


PRIOR_SHARES_DAYS = range(300, 431)  # "about a year before" the latest cover page
NINE_MONTH_DAYS = range(260, 291)
HISTORY_QUARTERS = 10


def _cover_total(rows: list[dict], latest: dict) -> float:
    return sum(r["val"] for r in rows if r["end"] == latest["end"] and r.get("accn") == latest.get("accn"))


def _prior_shares(doc: dict, ticker: str, cik: int) -> Fact | None:
    """Cover-page share count (all classes) from about a year before the latest one: the share-growth red line."""
    rows = doc.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
    rows = [r for r in rows.get("units", {}).get("shares", []) if r.get("form") in FORMS and r.get("val")]
    if not rows:
        return None
    latest_end = _day(max(r["end"] for r in rows))
    old = [r for r in rows if (latest_end - _day(r["end"])).days in PRIOR_SHARES_DAYS]
    if not old:
        return None
    pick = max(old, key=lambda x: (x["end"], x.get("filed", "")))
    return _fact(
        ticker,
        cik,
        "shares_outstanding_prior",
        _cover_total(old, pick),
        pick,
        "dei:EntityCommonStockSharesOutstanding",
    )


FIVE_YEARS_MAX_DAYS = 2009  # about 5.5 years: the oldest cover page compared with the latest
FIVE_YEARS_MIN_DAYS = 730  # under two years of comparable history: no five-year share change
SHARE_JUMP = 1.8  # a cover-to-cover change this large is a split, a reverse split or a SPAC listing


def _shares_long_ago(doc: dict, ticker: str, cik: int) -> list[Fact]:
    """Cover-page share count about five years before the latest one (the quality check's share change).

    Cover counts are not split-adjusted, and a SPAC listing starts with the shell's much smaller count: after a
    jump of ×1.8 (or ÷1.8) between two consecutive covers the history restarts, and a shares_history_break fact
    records the ratio and the first cover after it."""
    rows = doc.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
    rows = [r for r in rows.get("units", {}).get("shares", []) if r.get("form") in FORMS and r.get("val")]
    if not rows:
        return []
    latest_per_end: dict[str, dict] = {}
    for r in rows:
        if r["end"] not in latest_per_end or r.get("filed", "") > latest_per_end[r["end"]].get("filed", ""):
            latest_per_end[r["end"]] = r
    covers = [(r, _cover_total(rows, r)) for _, r in sorted(latest_per_end.items())]
    out: list[Fact] = []
    start = 0
    for i in range(1, len(covers)):
        ratio = covers[i][1] / covers[i - 1][1]
        if ratio >= SHARE_JUMP or ratio <= 1 / SHARE_JUMP:
            start = i
    tag = "dei:EntityCommonStockSharesOutstanding"
    latest_end = _day(covers[-1][0]["end"])
    if start and (latest_end - _day(covers[start][0]["end"])).days <= FIVE_YEARS_MAX_DAYS:
        r, _ = covers[start]  # a jump older than the window does not touch the comparison
        out.append(
            _fact(ticker, cik, "shares_history_break", covers[start][1] / covers[start - 1][1], r, tag)
        )
    usable = [(r, v) for r, v in covers[start:] if (latest_end - _day(r["end"])).days <= FIVE_YEARS_MAX_DAYS]
    if usable and (latest_end - _day(usable[0][0]["end"])).days >= FIVE_YEARS_MIN_DAYS:
        r, v = usable[0]
        out.append(_fact(ticker, cik, "shares_outstanding_5y", v, r, tag))
    return out


def _quarter_history(doc: dict, ticker: str, cik: int, tag: str) -> list[Fact]:
    """The latest fiscal quarters' revenue, newest first (revenue_q1 …). A fourth quarter is usually reported only
    inside the annual report: derived as the year minus the first nine months."""
    rows = [r for r in _rows(doc, "us-gaap", tag, "USD") if r.get("start")]
    by_end: dict[str, Fact] = {}
    for r in rows:
        if _days(r) in QUARTER_DAYS:
            by_end[r["end"]] = _fact(ticker, cik, "", r["val"], r, tag, start=True)
    for y in (r for r in rows if _days(r) in YEAR_DAYS):
        if y["end"] in by_end:
            continue
        nine = [r for r in rows if r["start"] == y["start"] and _days(r) in NINE_MONTH_DAYS]
        if not nine:
            continue
        n = max(nine, key=lambda x: x["end"])
        q4_start = (_day(n["end"]) + timedelta(days=1)).isoformat()
        by_end[y["end"]] = _fact(
            ticker,
            cik,
            "",
            y["val"] - n["val"],
            {**y, "start": q4_start},
            f"{tag} (年度 − 前三季)",
            start=True,
        )
    newest = sorted(by_end.values(), key=lambda f: f.period_end, reverse=True)[:HISTORY_QUARTERS]
    return [replace(f, item=f"revenue_q{i}") for i, f in enumerate(newest, 1)]


def parse_company_facts(ticker: str, doc: dict) -> list[Fact]:
    """Latest value per item; items a company does not report are left out. IFRS filers → []."""
    cik = int(doc.get("cik") or 0)
    found = [_shares_outstanding(doc, ticker, cik)]
    found.append(
        _latest_quarter(
            doc, ticker, cik, "diluted_shares", "WeightedAverageNumberOfDilutedSharesOutstanding", "shares"
        )
    )
    for item, groups in INSTANT.items():
        found.append(_pick(item, [_instant(doc, ticker, cik, item, g) for g in groups]))
    quarter = _newest(_latest_quarter(doc, ticker, cik, "revenue_quarter", t, "USD") for t in REVENUE_TAGS)
    found.append(quarter)
    found.append(_prior_shares(doc, ticker, cik))
    if quarter is not None:
        found += _quarter_history(doc, ticker, cik, quarter.tag)
    found.append(_newest(_ttm(doc, ticker, cik, t) for t in REVENUE_TAGS))
    found += [_newest(_ttm(doc, ticker, cik, t, item) for t in tags) for item, tags in CASH_FLOW_TTM.items()]
    found += [_newest(_ttm(doc, ticker, cik, t, item) for t in tags) for item, tags in INCOME_TTM.items()]
    found += _shares_long_ago(doc, ticker, cik)
    found = [f for f in found if f is not None]
    if found:  # which parser version wrote this set; IFRS filers stay [] and are not refetched
        end = max(f.period_end for f in found)
        found.append(Fact(ticker, cik, "facts_version", float(FACTS_VERSION), end, "", "", end, "版本标记"))
    return found


def facts_by_item(facts: Iterable[Fact]) -> dict[str, Fact]:
    return {f.item: f for f in facts}
