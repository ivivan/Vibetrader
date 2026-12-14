"""SEC XBRL company facts (data.sec.gov/api/xbrl/companyfacts) → the latest value of each item we use."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from vibetrader.models import Fact

FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A"}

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
}
# "Revenues" is the total line; contract revenue leaves out e.g. interest earned on reserves, so the total wins a tie
REVENUE_TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]
# 12-month cash-flow items (for the valuation's cash-flow check); fallback tags as for revenue.
# Some filers (e.g. Bloom Energy) leave the cash-flow stock-pay line out of companyfacts; the equity
# statement's stock-pay amount is the same expense (within capitalised amounts).
CASH_FLOW_TTM = {
    "operating_cash_flow_ttm": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex_ttm": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "sbc_ttm": [
        "ShareBasedCompensation",
        "AdjustmentsToAdditionalPaidInCapitalShareBasedCompensationStockOptionsRequisiteServicePeriodRecognition",
    ],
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
    found.append(
        _newest(_latest_quarter(doc, ticker, cik, "revenue_quarter", t, "USD") for t in REVENUE_TAGS)
    )
    found.append(_newest(_ttm(doc, ticker, cik, t) for t in REVENUE_TAGS))
    found += [_newest(_ttm(doc, ticker, cik, t, item) for t in tags) for item, tags in CASH_FLOW_TTM.items()]
    return [f for f in found if f is not None]


def facts_by_item(facts: Iterable[Fact]) -> dict[str, Fact]:
    return {f.item: f for f in facts}
