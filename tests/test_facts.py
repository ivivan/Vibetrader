import copy
import json
from datetime import date
from pathlib import Path

import pytest

from vibetrader.market.facts import facts_by_item, parse_company_facts

DOC = json.loads(
    (Path(__file__).parent / "fixtures" / "companyfacts_sample.json").read_text(encoding="utf-8")
)


@pytest.fixture
def facts():
    return facts_by_item(parse_company_facts("RKLB", DOC))


def test_items_found(facts):
    history = {i for i in facts if i == "shares_outstanding_prior" or i.removeprefix("revenue_q").isdigit()}
    assert "revenue_q1" in history
    assert set(facts) - history == {
        "shares_outstanding",
        "diluted_shares",
        "cash",
        "short_term_investments",
        "debt",
        "revenue_quarter",
        "revenue_ttm",
        "operating_cash_flow_ttm",
        "capex_ttm",
        "sbc_ttm",
        "facts_version",
    }
    assert all(f.ticker == "RKLB" and f.cik == 1819994 for f in facts.values())


def test_latest_shares_outstanding(facts):
    f = facts["shares_outstanding"]
    assert f.value == 598e6 and f.period_end == date(2026, 7, 31)
    assert f.form == "10-Q" and f.filed == date(2026, 8, 8) and f.accession == "0001-26-000020"
    assert f.tag == "dei:EntityCommonStockSharesOutstanding"


def test_share_classes_summed():
    doc = copy.deepcopy(DOC)
    rows = doc["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"]
    rows.append({**rows[-1], "val": 2000000})  # class B on the same cover page
    f = facts_by_item(parse_company_facts("RKLB", doc))["shares_outstanding"]
    assert f.value == 600e6


def test_cash_ignores_non_periodic_forms(facts):
    assert facts["cash"].value == 2.13e9 and facts["cash"].period_end == date(2026, 6, 30)


def test_newest_tag_wins(facts):
    f = facts["short_term_investments"]
    assert f.value == 170e6 and f.tag == "ShortTermInvestments"


def test_debt_sums_noncurrent_and_current(facts):
    f = facts["debt"]
    assert f.value == 450e6 and f.period_end == date(2026, 6, 30)
    assert f.tag == "LongTermDebtNoncurrent + LongTermDebtCurrent"


def test_diluted_shares_uses_quarter(facts):
    f = facts["diluted_shares"]
    assert f.value == 641e6 and f.period_start == date(2026, 4, 1)


def test_revenue_quarter_and_ttm(facts):
    q = facts["revenue_quarter"]
    assert q.value == 234e6 and q.period_start == date(2026, 4, 1) and q.period_end == date(2026, 6, 30)
    ttm = facts["revenue_ttm"]
    assert ttm.value == pytest.approx(602e6 + 434e6 - 267e6)
    assert ttm.period_end == date(2026, 6, 30) and ttm.form == "10-Q"
    assert ttm.tag == "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_ttm_is_annual_when_annual_is_newest():
    doc = copy.deepcopy(DOC)
    rows = doc["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    rows[:] = [r for r in rows if r["end"] <= "2025-12-31"]
    ttm = facts_by_item(parse_company_facts("RKLB", doc))["revenue_ttm"]
    assert ttm.value == 602e6 and ttm.period_end == date(2025, 12, 31) and ttm.form == "10-K"


def test_ttm_without_prior_year_ytd_falls_back_to_annual():
    doc = copy.deepcopy(DOC)
    rows = doc["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    rows[:] = [r for r in rows if r["end"] != "2025-06-30"]
    assert facts_by_item(parse_company_facts("RKLB", doc))["revenue_ttm"].value == 602e6


def test_minority_interest_when_reported():
    doc = copy.deepcopy(DOC)
    doc["facts"]["us-gaap"]["MinorityInterest"] = {
        "units": {
            "USD": [{"end": "2026-06-30", "val": 5e6, "accn": "x", "form": "10-Q", "filed": "2026-08-08"}]
        }
    }
    assert facts_by_item(parse_company_facts("RKLB", doc))["minority_interest"].value == 5e6


def test_ifrs_filer_has_no_facts():
    doc = {"cik": 1, "facts": {"ifrs-full": {"Revenue": {"units": {"USD": []}}}}}
    assert parse_company_facts("TSM", doc) == []


def _debt_doc(**tags):
    doc = copy.deepcopy(DOC)
    g = doc["facts"]["us-gaap"]
    for t in ("LongTermDebtNoncurrent", "LongTermDebtCurrent", "ConvertibleNotesPayable"):
        g.pop(t, None)
    for tag, val in tags.items():
        g[tag] = {
            "units": {
                "USD": [{"end": "2026-06-30", "val": val, "accn": "a", "form": "10-Q", "filed": "2026-08-08"}]
            }
        }
    return doc


def test_debt_takes_larger_group_on_same_date():
    doc = _debt_doc(LongTermDebt=100, ConvertibleNotesPayable=500)
    f = facts_by_item(parse_company_facts("RKLB", doc))["debt"]
    assert f.value == 500 and f.tag == "ConvertibleNotesPayable"


def test_debt_tag_lists_only_used_tags():
    f = facts_by_item(parse_company_facts("RKLB", _debt_doc(LongTermDebtNoncurrent=80)))["debt"]
    assert f.value == 80 and f.tag == "LongTermDebtNoncurrent"


def test_total_revenues_preferred_over_contract_revenue_on_same_period():
    # e.g. a stablecoin issuer: reserve interest is outside "contract revenue", "Revenues" is the total
    doc = copy.deepcopy(DOC)
    contract = doc["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    doc["facts"]["us-gaap"]["Revenues"] = {"units": {"USD": [{**r, "val": r["val"] * 4} for r in contract]}}
    f = facts_by_item(parse_company_facts("CRCL", doc))
    assert f["revenue_quarter"].value == 4 * 234e6 and f["revenue_quarter"].tag == "Revenues"
    assert f["revenue_ttm"].value == pytest.approx(4 * (602e6 + 434e6 - 267e6))
    assert f["revenue_ttm"].tag == "Revenues"


def test_cash_flow_items_ttm(facts):
    assert facts["operating_cash_flow_ttm"].value == pytest.approx(-200e6 - 120e6 + 90e6)
    assert facts["capex_ttm"].value == pytest.approx(100e6 + 60e6 - 40e6)
    assert facts["sbc_ttm"].value == pytest.approx(50e6 + 30e6 - 20e6)
    assert facts["capex_ttm"].tag == "PaymentsToAcquirePropertyPlantAndEquipment"
    assert facts["sbc_ttm"].period_end == date(2026, 6, 30)


EQUITY_SBC = (
    "AdjustmentsToAdditionalPaidInCapitalShareBasedCompensationStockOptionsRequisiteServicePeriodRecognition"
)


def test_sbc_falls_back_to_equity_statement_tag():
    # e.g. Bloom Energy: the cash-flow line is untagged in companyfacts, the equity-statement amount is there
    doc = copy.deepcopy(DOC)
    gaap = doc["facts"]["us-gaap"]
    gaap[EQUITY_SBC] = gaap.pop("ShareBasedCompensation")
    f = facts_by_item(parse_company_facts("BE", doc))["sbc_ttm"]
    assert f.value == pytest.approx(50e6 + 30e6 - 20e6)
    assert f.tag == EQUITY_SBC


def test_sbc_prefers_cash_flow_tag_on_same_period(facts):
    doc = copy.deepcopy(DOC)
    gaap = doc["facts"]["us-gaap"]
    gaap[EQUITY_SBC] = {
        "units": {"USD": [{**r, "val": r["val"] * 2} for r in gaap["ShareBasedCompensation"]["units"]["USD"]]}
    }
    f = facts_by_item(parse_company_facts("RKLB", doc))["sbc_ttm"]
    assert f.tag == "ShareBasedCompensation" and f.value == pytest.approx(60e6)


# --- history for red-line checks ----------------------------------------------------------------------------
def _cover(end: str, val: float, accn: str) -> dict:
    return {"end": end, "val": val, "accn": accn, "form": "10-Q", "filed": end}


def _rev(start: str, end: str, val: float, form: str = "10-Q") -> dict:
    return {"start": start, "end": end, "val": val, "accn": f"a-{end}", "form": form, "filed": end}


def _doc(covers=(), revenue=(), extra=None) -> dict:
    gaap = {"Revenues": {"units": {"USD": list(revenue)}}}
    gaap.update({tag: {"units": {"USD": list(rows)}} for tag, rows in (extra or {}).items()})
    return {
        "cik": 1,
        "facts": {
            "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": list(covers)}}},
            "us-gaap": gaap,
        },
    }


def test_prior_share_count_about_a_year_earlier():
    doc = _doc(
        covers=[
            _cover("2026-10-31", 600, "c3"),
            _cover("2026-07-31", 590, "c2"),
            _cover("2025-10-30", 500, "c1"),
            _cover("2025-10-30", 20, "c1"),  # second share class on the same cover
        ]
    )
    f = facts_by_item(parse_company_facts("X", doc))
    assert f["shares_outstanding"].value == 600
    assert f["shares_outstanding_prior"].value == 520
    assert f["shares_outstanding_prior"].period_end == date(2025, 10, 30)


def test_prior_share_count_absent_when_history_short():
    doc = _doc(covers=[_cover("2026-10-31", 600, "c3"), _cover("2026-07-31", 590, "c2")])
    assert "shares_outstanding_prior" not in facts_by_item(parse_company_facts("X", doc))


QUARTERS = [
    _rev("2025-01-01", "2025-03-31", 100),
    _rev("2025-04-01", "2025-06-30", 110),
    _rev("2025-07-01", "2025-09-30", 120),
    _rev("2025-01-01", "2025-09-30", 330),  # nine months
    _rev("2025-01-01", "2025-12-31", 470, "10-K"),  # year: Q4 = 140
    _rev("2026-01-01", "2026-03-31", 150),
    _rev("2026-04-01", "2026-06-30", 160),
    _rev("2026-07-01", "2026-09-30", 170),
]


def test_quarterly_revenue_history_newest_first():
    f = facts_by_item(parse_company_facts("X", _doc(revenue=QUARTERS)))
    assert f["revenue_q1"].value == 170 and f["revenue_q1"].period_end == date(2026, 9, 30)
    assert f["revenue_q1"].period_start == date(2026, 7, 1)
    assert [f[f"revenue_q{i}"].value for i in range(1, 8)] == [170, 160, 150, 140, 120, 110, 100]
    assert "revenue_q8" not in f


def test_fourth_quarter_derived_from_annual_minus_nine_months():
    q4 = facts_by_item(parse_company_facts("X", _doc(revenue=QUARTERS)))["revenue_q4"]
    assert q4.value == 140
    assert q4.period_start == date(2025, 10, 1) and q4.period_end == date(2025, 12, 31)
    assert q4.tag.endswith("(年度 − 前三季)") and q4.form == "10-K"


def test_at_most_ten_quarters():
    rows = []
    for y in range(2022, 2027):
        for qs, qe in [("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30"), ("10-01", "12-31")]:
            rows.append(_rev(f"{y}-{qs}", f"{y}-{qe}", 10))
    f = facts_by_item(parse_company_facts("X", _doc(revenue=rows)))
    assert "revenue_q10" in f and "revenue_q11" not in f
    assert f["revenue_q1"].period_end == date(2026, 12, 31)


# --- quality check items -----------------------------------------------------------------------------------
def _year(v: float) -> list[dict]:
    return [_rev("2025-01-01", "2025-12-31", v, "10-K")]


def test_income_items_ttm():
    doc = _doc(
        revenue=_year(1000),
        extra={
            "GrossProfit": _year(400),
            "CostOfRevenue": _year(600),
            "OperatingIncomeLoss": _year(150),
            "NetIncomeLoss": _year(100),
            "InterestExpense": _year(30),
        },
    )
    f = facts_by_item(parse_company_facts("X", doc))
    items = (
        "gross_profit_ttm",
        "cost_of_revenue_ttm",
        "operating_income_ttm",
        "net_income_ttm",
        "interest_expense_ttm",
    )
    assert [f[k].value for k in items] == [400, 600, 150, 100, 30]


def test_interest_expense_fallback_tag():
    doc = _doc(extra={"InterestExpenseNonoperating": _year(12)})
    assert facts_by_item(parse_company_facts("X", doc))["interest_expense_ttm"].value == 12


def test_cost_of_goods_fallback_tag():
    doc = _doc(extra={"CostOfGoodsAndServicesSold": _year(70)})
    assert facts_by_item(parse_company_facts("X", doc))["cost_of_revenue_ttm"].value == 70


def _quarterly_covers(first: int, last: int, val) -> list[dict]:
    """One cover page per quarter; val(year, month) gives the share count."""
    return [
        _cover(f"{y}-{m:02d}-28", val(y, m), f"c{y}{m}")
        for y in range(first, last + 1)
        for m in (2, 5, 8, 11)
    ]


def test_share_count_five_years_earlier():
    doc = _doc(covers=_quarterly_covers(2019, 2026, lambda y, m: 100 + (y - 2019)))
    f = facts_by_item(parse_company_facts("X", doc))
    age = (date(2026, 11, 28) - f["shares_outstanding_5y"].period_end).days
    assert 4.5 * 365 <= age <= 5.5 * 365
    assert "shares_history_break" not in f


def test_share_history_restarts_after_split():
    covers = _quarterly_covers(2019, 2026, lambda y, m: 50 if (y, m) < (2022, 8) else 1000 + y)
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert f["shares_outstanding_5y"].period_end == date(2022, 8, 28)
    assert f["shares_history_break"].period_end == date(2022, 8, 28)
    assert f["shares_history_break"].value == pytest.approx((1000 + 2022) / 50)


def test_reverse_split_also_restarts():
    covers = _quarterly_covers(2019, 2026, lambda y, m: 1000 if y < 2023 else 100)
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert f["shares_outstanding_5y"].period_end == date(2023, 2, 28)


def test_share_history_under_two_years_after_jump_absent():
    covers = _quarterly_covers(2019, 2026, lambda y, m: 40 if y < 2025 else 400)  # SPAC-like jump
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert "shares_outstanding_5y" not in f and "shares_history_break" in f


def test_capex_falls_back_to_productive_assets_tag():
    doc = _doc(
        extra={
            "PaymentsToAcquirePropertyPlantAndEquipment": [_rev("2016-01-01", "2016-12-31", 5, "10-K")],
            "PaymentsToAcquireProductiveAssets": _year(90),  # e.g. Amazon since 2017
        }
    )
    assert facts_by_item(parse_company_facts("X", doc))["capex_ttm"].value == 90


def test_old_jump_outside_window_not_reported():
    covers = [_cover("2005-02-28", 100, "old"), *_quarterly_covers(2019, 2026, lambda y, m: 1000 + y)]
    f = facts_by_item(parse_company_facts("X", _doc(covers=covers)))
    assert "shares_history_break" not in f and "shares_outstanding_5y" in f


def test_facts_carry_a_version_marker():
    from vibetrader.market.facts import FACTS_VERSION

    f = facts_by_item(parse_company_facts("X", _doc(revenue=_year(1000))))
    assert f["facts_version"].value == FACTS_VERSION


def test_no_version_marker_without_us_gaap_facts():
    assert parse_company_facts("X", {"cik": 1, "facts": {"ifrs-full": {}}}) == []


def test_stockholders_equity_with_fallback_tag():
    row = {"end": "2026-06-30", "val": 7e8, "accn": "x", "form": "10-Q", "filed": "2026-08-08"}
    tag = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
    doc = _doc(revenue=_year(1000), extra={tag: [row]})
    assert facts_by_item(parse_company_facts("X", doc))["stockholders_equity"].value == 7e8


def test_facts_version_is_two():
    from vibetrader.market.facts import FACTS_VERSION

    assert FACTS_VERSION == 2
