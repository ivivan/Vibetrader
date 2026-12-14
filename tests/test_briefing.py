from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from vibetrader.models import Fact
from vibetrader.valuation.briefing import (
    base_date,
    earnings_since,
    filings_since,
    inputs_vs_facts,
    market_table,
    relative_moves,
)
from vibetrader.valuation.params import load_valuation

RKLB_FILE = load_valuation(Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml")
CUT = date(2026, 9, 22)
ET = ZoneInfo("America/New_York")


def _series(ticker: str, before: float, after: float, end=date(2026, 12, 9)) -> pd.DataFrame:
    days = pd.bdate_range("2026-09-01", end).date
    closes = [before if d <= CUT else after for d in days]
    return pd.DataFrame({"ticker": ticker, "date": days, "close": closes})


PRICES = pd.concat(
    [
        _series("RKLB", 72.00, 58.06),
        _series("SPY", 767.81, 724.75),
        _series("QQQ", 741.21, 653.69),
        _series("^TNX", 5.11, 4.93),
        _series("^IRX", 4.03, 4.24),
        _series("^VIX", 15.18, 26.23),
    ],
    ignore_index=True,
)
BLANK = pd.DataFrame({"ticker": ["RKLB"], "date": [date(2026, 12, 10)], "close": [float("nan")]})
PRICES_WITH_BLANK = pd.concat([PRICES, BLANK], ignore_index=True)


def _filing(acc, filed, form, desc=""):
    return {
        "ticker": "RKLB",
        "cik": 1,
        "accession": acc,
        "form": form,
        "filed": filed,
        "report_date": None,
        "items": "",
        "description": desc or form,
        "url": f"https://www.sec.gov/x/{acc}",
    }


FILINGS = pd.DataFrame(
    [
        _filing("q3", date(2026, 11, 9), "10-Q"),
        _filing("k3", date(2026, 11, 9), "8-K"),
        _filing("k2", date(2026, 10, 14), "8-K"),
        _filing("k1", date(2026, 9, 1), "8-K"),
        *[
            _filing(
                f"f{i}",
                date(2026, 10, 2) if i == 0 else date(2026, 12, 4) if i == 11 else date(2026, 11, 25),
                "4",
            )
            for i in range(12)
        ],
    ]
).sort_values("filed", ascending=False)


def _ev(d, est, rep=None, surprise=None):
    return {
        "ticker": "RKLB",
        "when": datetime(d.year, d.month, d.day, 16, tzinfo=ET),
        "eps_estimate": est,
        "eps_reported": rep,
        "surprise_pct": surprise,
    }


EARNINGS = pd.DataFrame(
    [
        _ev(date(2026, 8, 10), -0.08, -0.08, -4.34),
        _ev(date(2026, 11, 9), -0.07, -0.12, -80.59),
        _ev(date(2027, 2, 25), -0.03),
    ]
)


def _fact(item, value, end=date(2026, 9, 30), tag="Tag"):
    return Fact("RKLB", 1, item, value, end, "10-Q", "acc", date(2026, 11, 9), tag)


RKLB_FACTS = {
    "shares_outstanding": _fact(
        "shares_outstanding", 632_020_915, date(2026, 11, 4), "dei:EntityCommonStockSharesOutstanding"
    ),
    "diluted_shares": _fact(
        "diluted_shares", 652_263_684, tag="WeightedAverageNumberOfDilutedSharesOutstanding"
    ),
    "cash": _fact("cash", 4_447_665_000),
    "short_term_investments": _fact("short_term_investments", 160_290_000),
    "debt": _fact("debt", 1_716_000, tag="LongTermDebtNoncurrent"),
}


def test_base_date_prefers_price_date():
    assert base_date(RKLB_FILE) == date(2026, 9, 22)


def test_market_table_values_and_changes():
    t = market_table(PRICES, "RKLB", CUT, date(2026, 12, 9))
    row = t.set_index("项目")
    assert list(row.index) == ["RKLB", "SPY", "QQQ", "10年期美债收益率", "3个月美债收益率", "VIX 波动率指数"]
    assert row.loc["RKLB", "变化"] == "-19.4%"  # 72.00 → 58.06
    assert row.loc["10年期美债收益率", "变化"] == "-0.18 个百分点"
    assert row.loc["VIX 波动率指数", "变化"] == "+11.05 点"


def test_market_table_skips_blank_close():
    t = market_table(PRICES_WITH_BLANK, "RKLB", CUT, date(2026, 12, 10)).set_index("项目")
    assert t.loc["RKLB", "最新日期"] == "2026-12-09" and t.loc["RKLB", "变化"] == "-19.4%"


def test_market_table_missing_series():
    t = market_table(PRICES[PRICES["ticker"] != "^IRX"], "RKLB", CUT, date(2026, 12, 9)).set_index("项目")
    assert t.loc["3个月美债收益率", "变化"] == "—" and t.loc["3个月美债收益率", "最新"] == "—"
    assert t.loc["SPY", "变化"] == "-5.6%"


def test_relative_moves():
    lines = relative_moves(PRICES, "RKLB", CUT, date(2026, 12, 9))
    assert lines[0] == "RKLB 相对 SPY：-13.8 个百分点"  # -19.4% vs -5.6%
    assert relative_moves(PRICES[PRICES["ticker"] != "QQQ"], "RKLB", CUT, date(2026, 12, 9)) == lines[:1]


def test_filings_since_collapses_form4():
    df, notes = filings_since(FILINGS, date(2026, 9, 23), date(2026, 12, 11))
    assert list(df["form"]) == ["10-Q", "8-K", "8-K"]
    assert notes == ["内部人交易（Form 4）12 笔，2026-10-02 至 2026-12-04"]


def test_filings_since_old_as_of_note():
    _, notes = filings_since(FILINGS, date(2025, 1, 2), date(2026, 12, 11))
    assert any("只保存了最近一年" in n for n in notes)


def test_earnings_since_and_next():
    df, nxt = earnings_since(EARNINGS, date(2026, 9, 23), date(2026, 12, 11))
    assert len(df) == 1 and df.iloc[0]["EPS 实际"] == -0.12
    assert nxt.startswith("2027-02-25")


def test_inputs_vs_facts_shares_and_net_debt():
    t = inputs_vs_facts(RKLB_FILE, RKLB_FACTS)
    base = t[(t["项目"] == "稀释后股数") & (t["情景"] == "基准")].iloc[0]
    assert base["文件数值"] == "700M" and base["最新财报"] == "632M" and base["差异"] == "+10.8%"
    nd = t[(t["项目"] == "净债务") & (t["情景"] == "基准")].iloc[0]
    assert nd["最新财报"] == "-$4.61B" and nd["XBRL 标签"] == "计算"
    avg = t[t["项目"] == "上季度平均稀释股数（非情景股数）"].iloc[0]
    assert avg["最新财报"] == "652M" and "WeightedAverage" in avg["XBRL 标签"]


def test_inputs_vs_facts_none_without_facts():
    assert inputs_vs_facts(RKLB_FILE, {}) is None


def test_earnings_since_missing_numbers_shown_as_dash():
    today_report = pd.DataFrame([_ev(date(2026, 12, 11), -0.05)])
    df, _ = earnings_since(today_report, date(2026, 9, 23), date(2026, 12, 11))
    assert df.iloc[0]["EPS 实际"] == "—" and df.iloc[0]["EPS 预期"] == -0.05


def test_position_in_band_gap_not_quoted_twice():
    from vibetrader.valuation.briefing import _position
    from vibetrader.valuation.engine import evaluate

    vf = load_valuation(Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml")
    r = evaluate(vf, 92.0, date(2026, 9, 22), date(2026, 9, 23))
    assert _position(r) == "价格介于「需验证区间」与「牛市定价」之间，最接近牛市情景"
    r = evaluate(vf, 50.0, date(2026, 9, 22), date(2026, 9, 23))
    assert _position(r) == "价格带「基准区间」，最接近基准情景"


def test_earnings_timing_in_chinese():
    from vibetrader.valuation.briefing import timing_zh

    tz = ZoneInfo("America/New_York")
    assert timing_zh(datetime(2027, 2, 25, 16, 5, tzinfo=tz)) == "盘后"
    assert timing_zh(datetime(2027, 2, 24, 6, 0, tzinfo=tz)) == "盘前"
    assert timing_zh(datetime(2027, 2, 24, 0, 0, tzinfo=tz)) == "时间未公布"
