import math
import re
from datetime import date, datetime

import pandas as pd
import pytest

from vibetrader.analysis.moves import (
    NOT_FOUND,
    Cause,
    DayMove,
    day_move,
    describe,
    filing_name,
    move_causes,
    short_label,
)


def bars(
    ticker: str, closes: list[float], spread: float = 0.01, start: date = date(2025, 1, 1)
) -> pd.DataFrame:
    days = pd.bdate_range(start, periods=len(closes)).date
    return pd.DataFrame(
        {
            "ticker": ticker,
            "date": list(days),
            "open": closes,
            "high": [c * (1 + spread) for c in closes],
            "low": [c * (1 - spread) for c in closes],
            "close": closes,
            "volume": 1e6,
        }
    )


def path(returns: list[float], start: float = 100.0) -> list[float]:
    out = [start]
    for r in returns:
        out.append(out[-1] * (1 + r))
    return out


def last_day(df: pd.DataFrame) -> date:
    return df["date"].iloc[-1]


def test_quiet_day_not_sharp():
    p = pd.concat([bars("X", [100] * 40 + [101]), bars("QQQ", [100] * 41)])
    m = day_move(p, "X", last_day(p))
    assert m.change == pytest.approx(0.01) and m.sharp is False


def test_sharp_needs_three_percent_and_atr():
    calm = pd.concat([bars("X", [100] * 40 + [103.5]), bars("QQQ", [100] * 41)])
    assert day_move(calm, "X", last_day(calm)).sharp is True
    wild = pd.concat([bars("X", [100] * 40 + [105], spread=0.04), bars("QQQ", [100] * 41)])
    assert day_move(wild, "X", last_day(wild)).sharp is False  # usual range ≈ 8%: 5% is ordinary


def _wave(n: int, amp: float = 0.005) -> list[float]:
    return [amp * math.sin(i) for i in range(n)]


def test_beta_estimated_from_history():
    r = _wave(120)
    p = pd.concat([bars("X", path([2 * x for x in r])), bars("QQQ", path(r))])
    assert day_move(p, "X", last_day(p)).beta == pytest.approx(2, rel=0.05)


def test_beta_defaults_to_one_with_short_history():
    r = _wave(30)
    p = pd.concat([bars("X", path([2 * x for x in r])), bars("QQQ", path(r))])
    assert day_move(p, "X", last_day(p)).beta == 1.0


def test_own_move_label():
    p = pd.concat([bars("X", [100] * 30 + [92]), bars("QQQ", [100] * 30 + [99])])
    m = day_move(p, "X", last_day(p))
    assert m.sharp and m.market == pytest.approx(-0.01) and m.market_led is False


def test_high_beta_follows_market():
    r = _wave(100)
    p = pd.concat([bars("X", path([3 * x for x in r] + [-0.06])), bars("QQQ", path([*r, -0.02]))])
    m = day_move(p, "X", last_day(p))
    assert m.sharp and m.beta == pytest.approx(3, rel=0.05) and m.market_led is True


def test_missing_benchmark():
    p = bars("X", [100] * 30 + [90])
    m = day_move(p, "X", last_day(p))
    assert m.market is None and m.market_led is None
    assert "没有大盘数据" in describe(m, [])


def test_no_previous_close_returns_none():
    p = bars("X", [100])
    assert day_move(p, "X", last_day(p)) is None


def texts(causes: list[Cause]) -> list[str]:
    return [c.text for c in causes]


EMPTY_EARN = pd.DataFrame(columns=["ticker", "when"])
EMPTY_FIL = pd.DataFrame(columns=["ticker", "form", "filed", "items"])
PREV, DAY = date(2026, 12, 15), date(2026, 12, 16)


def earn(*whens: datetime) -> pd.DataFrame:
    return pd.DataFrame({"ticker": "X", "when": pd.Series(list(whens), dtype=object)})


def fil(*rows: tuple[str, date, str]) -> pd.DataFrame:
    return pd.DataFrame([{"ticker": "X", "form": f, "filed": d, "items": i} for f, d, i in rows])


def test_cause_window():
    causes = move_causes(
        PREV,
        DAY,
        earn(datetime(2026, 12, 15, 17, 0), datetime(2026, 12, 16, 8, 0)),
        fil(("8-K", date(2026, 12, 14), "8.01"), ("8-K", DAY, "2.02,9.01")),
        None,
    )
    assert texts(causes) == ["盘后发布财报", "盘前发布财报", "8-K（业绩公告）"]


def test_untimed_earnings_hedged():
    assert texts(move_causes(PREV, DAY, earn(datetime(2026, 12, 15)), EMPTY_FIL, None)) == [
        "财报（时间未公布，可能相关）"
    ]


def test_friday_filing_counts_for_monday():
    fri, mon = date(2026, 12, 11), date(2026, 12, 14)
    assert texts(move_causes(fri, mon, EMPTY_EARN, fil(("8-K", fri, "5.02")), None)) == [
        "8-K（董事或高管变动）"
    ]


def _sale(planned) -> pd.DataFrame:
    return pd.DataFrame([{"filed": DAY, "code": "S", "shares": 10_000, "price": 120.0, "planned": planned}])


def test_insider_sale_counted_and_plan_excluded():
    assert texts(move_causes(PREV, DAY, EMPTY_EARN, EMPTY_FIL, _sale(False))) == ["内部人士卖出约 120 万美元"]
    assert texts(move_causes(PREV, DAY, EMPTY_EARN, EMPTY_FIL, _sale(None))) == ["内部人士卖出约 120 万美元"]
    assert texts(move_causes(PREV, DAY, EMPTY_EARN, EMPTY_FIL, _sale(True))) == []


def test_filing_names():
    assert filing_name("10-Q", "") == "季报"
    assert filing_name("10-K/A", "") == "年报（修订）"
    assert filing_name("8-K", "5.02,7.01") == "8-K（董事或高管变动；公开披露）"
    assert filing_name("8-K", "6.03") == "8-K（项目 6.03）"
    assert filing_name("8-K", None) == "8-K"


def _m(change, market, beta, led, ticker="X", measured=True) -> DayMove:
    return DayMove(ticker, DAY, PREV, change, market, beta, True, led, measured)


def test_short_labels():
    filing = [Cause("8-K（公开披露）", "https://x")]
    assert short_label(_m(-0.057, 0.02, 2.3, False), filing) == "个股 -5.7% · 有公告"
    assert short_label(_m(0.181, 0.018, 1.0, False), []) == "个股 +18.1% · 无公告"
    assert short_label(_m(-0.122, -0.065, 2.6, True), []) == "随大盘 -12.2%"
    assert short_label(_m(-0.128, -0.065, 2.8, True), filing) == "随大盘 -12.8% · 有公告"
    assert short_label(_m(-0.06, None, 1.0, None), []) == "-6.0% · 无大盘数据"


def test_describe_own_sentences():
    text = describe(_m(-0.057, 0.02, 2.3, False, "RKLB"), [Cause("8-K（公开披露；其他事项）", "https://x")])
    assert text == (
        "下跌 5.7%，同一天大盘上涨 2.0%。RKLB 平时涨跌约是大盘的 2.3 倍，照此本应上涨约 4.6%，"
        "实际比这低约 10.3 个百分点，所以主要是公司自身的原因。当天公告：8-K（公开披露；其他事项）。"
    )


def test_describe_beat_says_higher():
    # up 18.1% on a +1.8% day, beta 1: the stock did far better than expected, never "差了"
    text = describe(_m(0.181, 0.018, 1.0, False), [])
    assert "本应上涨约 1.8%，实际比这高约 16.3 个百分点" in text and "差了" not in text


def test_describe_market_led():
    text = describe(_m(-0.122, -0.065, 2.6, True, "RKLB"), [])
    assert "本应下跌约 16.9%" in text and "所以主要是跟随大盘" in text and NOT_FOUND not in text


def test_describe_not_found():
    assert describe(_m(0.11, 0.003, 1.0, False), []).endswith(NOT_FOUND + "。")


def test_describe_short_history():
    text = describe(_m(-0.08, -0.01, 1.0, False, measured=False), [])
    assert "上市时间较短，按与大盘同幅度估算" in text and "倍" not in text


def test_describe_no_market():
    assert "没有大盘数据，无法判断是否跟随大盘。" in describe(_m(-0.06, None, 1.0, None), [])


def test_describe_links():
    causes = [Cause("8-K（业绩公告）", "https://a"), Cause("季报", "https://b"), Cause("盘后发布财报")]
    text = describe(_m(-0.08, -0.01, 1.0, False), causes, links=True)
    assert "[8-K（业绩公告）](https://a)" in text and "[季报](https://b)" in text and "盘后发布财报" in text


def test_texts_are_chinese():
    outs = [
        describe(_m(-0.082, -0.01, 1.0, False), []),
        describe(_m(-0.041, -0.035, 1.2, True), []),
        describe(_m(-0.06, None, 1.0, None), []),
        short_label(_m(-0.06, None, 1.0, None), []),
        *(filing_name(f, i) for f, i in (("10-Q", ""), ("10-K", ""), ("8-K", "2.02"), ("8-K", "6.03"))),
    ]
    assert all(re.search(r"[一-鿿]", s) for s in outs)


def test_timezone_aware_earnings_use_new_york_time():
    from zoneinfo import ZoneInfo

    utc = datetime(2026, 12, 15, 21, 5, tzinfo=ZoneInfo("UTC"))  # 16:05 in New York: after the close
    assert texts(move_causes(PREV, DAY, earn(utc), EMPTY_FIL, None)) == ["盘后发布财报"]


def test_own_part_past_threshold_is_sharp_even_when_raw_change_is_not():
    # a stock with a wide daily range (≈ 10%, so 1.5 × ATR ≈ 15%) whose own moves are usually tiny falls 6% on a
    # day the market rises 2%: its own part (≈ −10%) is far outside its usual own wobble
    r = _wave(100)
    stock = bars("X", path([2 * x for x in r] + [-0.06]), spread=0.05)
    p = pd.concat([stock, bars("QQQ", path([*r, 0.02]))])
    m = day_move(p, "X", last_day(p))
    assert m.sharp is True and m.market_led is False
