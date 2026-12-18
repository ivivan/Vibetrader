import re
from datetime import date, timedelta

import pandas as pd

from vibetrader.models import Fact, InsiderTrade, LeadDoc, Sentiment
from vibetrader.redlines.checks import Inputs, LineResult, check_line, new_lead_count, summary
from vibetrader.redlines.params import LineStatus, RedLine
from vibetrader.store.sqlite import INSIDER_COLUMNS

TODAY = date(2026, 12, 16)
MESSAGES: list[str] = []


def fact(item, value, end=date(2026, 9, 30), start=None):
    return Fact("X", 1, item, value, end, "10-Q", "a", end, "Tag", start)


def quarters(values_newest_first, last_end=date(2026, 9, 30)):
    """revenue_q1.. with quarter ends stepping back ~91 days."""
    out = {}
    for i, v in enumerate(values_newest_first, 1):
        end = last_end - timedelta(days=91 * (i - 1))
        out[f"revenue_q{i}"] = fact(f"revenue_q{i}", v, end, end - timedelta(days=90))
    return out


def trades(rows):
    return pd.DataFrame(
        [
            vars(InsiderTrade("X", f"a{i}", 0, d, d, "Jane", "CEO", c, n, p, plan))
            for i, (d, c, n, p, plan) in enumerate(rows)
        ],
        columns=INSIDER_COLUMNS,
    )


def inputs(**kw):
    base = {
        "today": TODAY,
        "price": 50.0,
        "price_date": date(2026, 12, 15),
        "values": {"bear": 10.0, "base": 30.0, "bull": 60.0},
        "rsi": 55.0,
        "sma200": 45.0,
        "facts": {},
        "insider": trades([]),
        "latest_filing": None,
        "insider_fetched": True,
    }
    base.update(kw)
    return Inputs(**base)


def run(check_type, fields, **kw) -> LineResult:
    r = check_line(RedLine("某条红线", check_type, fields), inputs(**kw))
    MESSAGES.append(r.message)
    assert r.text == "某条红线" and r.written is False and r.review_due is False
    return r


BULL = {"scenario": "bull"}


def test_price_above_value_hit():
    assert run("price_above_value", BULL, price=61.0).state == "hit"


def test_price_above_value_near():
    assert run("price_above_value", BULL, price=55.0).state == "near"


def test_price_above_value_ok():
    r = run("price_above_value", BULL)
    assert r.state == "ok" and "$50.00" in r.message and "$60.00" in r.message


def test_price_above_value_unknown():
    assert run("price_above_value", BULL, values=None).state == "unknown"
    assert run("price_above_value", BULL, price=None).state == "unknown"


HOT = {"rsi": 70.0, "above_ma200": 0.5}


def test_hot_momentum_hit():
    assert run("hot_momentum", HOT, rsi=75.0, price=70.0, sma200=45.0).state == "hit"


def test_hot_momentum_near():
    assert run("hot_momentum", HOT, rsi=75.0).state == "near"
    assert run("hot_momentum", HOT, price=70.0).state == "near"


def test_hot_momentum_ok():
    assert run("hot_momentum", HOT).state == "ok"


def test_hot_momentum_unknown():
    assert run("hot_momentum", HOT, sma200=float("nan")).state == "unknown"
    assert run("hot_momentum", HOT, rsi=None).state == "unknown"


def shares(now, prior):
    return {
        "shares_outstanding": fact("shares_outstanding", now, date(2026, 10, 31)),
        "shares_outstanding_prior": fact("shares_outstanding_prior", prior, date(2025, 10, 30)),
    }


def test_share_growth_hit():
    assert run("share_growth", {"max": 0.10}, facts=shares(112, 100)).state == "hit"


def test_share_growth_near():
    assert run("share_growth", {"max": 0.10}, facts=shares(108, 100)).state == "near"


def test_share_growth_ok():
    r = run("share_growth", {"max": 0.10}, facts=shares(102, 100))
    assert r.state == "ok" and "2025-10-30" in r.message


def test_share_growth_unknown():
    assert run("share_growth", {"max": 0.10}, facts={}).state == "unknown"


GROWTH = {"min": 0.15, "quarters": 2}


def test_revenue_growth_hit():  # q1 +10%, q2 +10% vs a year earlier
    assert run("revenue_growth", GROWTH, facts=quarters([110, 110, 100, 100, 100, 100])).state == "hit"


def test_revenue_growth_near():  # only the latest quarter below
    assert run("revenue_growth", GROWTH, facts=quarters([110, 130, 100, 100, 100, 100])).state == "near"


def test_revenue_growth_ok():
    r = run("revenue_growth", GROWTH, facts=quarters([130, 130, 100, 100, 100, 100]))
    assert r.state == "ok" and "2026-09-30" in r.message


def test_revenue_growth_unknown_when_year_earlier_missing():
    assert run("revenue_growth", GROWTH, facts=quarters([110, 110, 100, 100])).state == "unknown"


def runway(cash, ocf, capex, sti=None):
    f = {
        "cash": fact("cash", cash),
        "operating_cash_flow_ttm": fact("operating_cash_flow_ttm", ocf),
        "capex_ttm": fact("capex_ttm", capex),
    }
    if sti is not None:
        f["short_term_investments"] = fact("short_term_investments", sti)
    return f


def test_cash_runway_hit():  # 150 cash+investments, burn 100/yr → 1.5 years
    assert run("cash_runway", {"min_years": 2}, facts=runway(100, -80, 20, sti=50)).state == "hit"


def test_cash_runway_near():  # 250 / 100 → 2.5 years (< 3)
    assert run("cash_runway", {"min_years": 2}, facts=runway(250, -80, 20)).state == "near"


def test_cash_runway_ok():
    assert run("cash_runway", {"min_years": 2}, facts=runway(500, -80, 20)).state == "ok"


def test_cash_runway_self_funding():
    r = run("cash_runway", {"min_years": 2}, facts=runway(10, 100, 20))
    assert r.state == "ok" and "自我造血" in r.message


def test_cash_runway_unknown():
    assert run("cash_runway", {"min_years": 2}, facts={"cash": fact("cash", 10)}).state == "unknown"


SELL = {"min_usd": 1_000_000, "days": 90}
D = TODAY - timedelta(days=10)


def test_insider_selling_hit():
    r = run("insider_selling", SELL, insider=trades([(D, "S", 20000, 60.0, False)]), facts=shares(1, 1))
    assert r.state == "hit"


def test_insider_selling_near():
    assert (
        run("insider_selling", SELL, insider=trades([(D, "S", 10000, 60.0, False)]), facts=shares(1, 1)).state
        == "near"
    )


def test_insider_selling_planned_sales_do_not_count():
    r = run("insider_selling", SELL, insider=trades([(D, "S", 50000, 60.0, True)]), facts=shares(1, 1))
    assert r.state == "ok" and "计划内" in r.message


def test_insider_selling_old_and_non_sales_ignored():
    rows = [
        (TODAY - timedelta(days=120), "S", 50000, 60.0, False),
        (D, "M", 50000, 1.0, False),
        (D, "F", 50000, 60.0, False),
    ]
    assert run("insider_selling", SELL, insider=trades(rows), facts=shares(1, 1)).state == "ok"


def test_insider_selling_unstated_plan_counted_and_said():
    r = run("insider_selling", SELL, insider=trades([(D, "S", 20000, 60.0, None)]), facts=shares(1, 1))
    assert r.state == "hit" and "未注明" in r.message


def test_insider_selling_ok_without_rows():
    assert run("insider_selling", SELL, facts=shares(1, 1)).state == "ok"


def test_insider_selling_unknown_before_first_fetch():
    r = run("insider_selling", SELL, facts=shares(1, 1), insider_fetched=False)
    assert r.state == "unknown" and "尚未获取" in r.message


def test_hot_momentum_below_average_wording():
    r = run("hot_momentum", HOT, price=40.0, sma200=50.0)
    assert "低 20%" in r.message and "-" not in r.message.split("200 日均线")[1].split("（")[0]


def test_share_growth_without_current_count():
    f = {"shares_outstanding_prior": fact("shares_outstanding_prior", 100), "cash": fact("cash", 1)}
    r = run("share_growth", {"max": 0.10}, facts=f)
    assert r.state == "unknown" and "没有这家公司的封面流通股数" in r.message


def test_insider_selling_unknown_without_sec_data():
    assert run("insider_selling", SELL, facts={}).state == "unknown"


def test_written_line_status_and_review():
    line = RedLine("Neutron 推迟", None, {}, LineStatus("near", date(2026, 12, 1), "有推迟迹象"))
    r = check_line(line, inputs(latest_filing=date(2026, 12, 10)))
    assert (r.state, r.written, r.review_due) == ("near", True, True)
    assert r.message == "2026-12-01 核查：有推迟迹象"
    assert check_line(line, inputs(latest_filing=date(2026, 11, 30))).review_due is False
    MESSAGES.append(r.message)


def test_written_line_unchecked():
    r = check_line(RedLine("x", None, {}, None), inputs())
    assert (r.state, r.review_due) == ("unknown", True)
    MESSAGES.append(r.message)


def test_summary_worst_icon_and_count():
    def lr(state):
        return LineResult("t", state, "m", False, False)

    assert summary([lr("ok"), lr("near"), lr("hit")]) == "🔴 1/3"
    assert summary([lr("ok"), lr("unknown")]) == "⚪ 0/2"
    assert summary([lr("ok"), lr("near")]) == "🟡 0/2"
    assert summary([lr("ok")]) == "🟢 0/1"
    assert summary([]) == "—"


def test_price_check_without_price_says_so_even_without_values():
    r = run("price_above_value", {"scenario": "bull"}, price=None, values=None)
    assert r.state == "unknown" and r.message == "没有价格数据。"


def test_hot_momentum_states_its_date():
    assert "截至 2026-12-15" in run("hot_momentum", HOT).message


def test_insider_message_states_newest_filing_and_unpriced_sales():
    d = TODAY - timedelta(days=5)
    r = run(
        "insider_selling",
        {"min_usd": 2e7, "days": 90},
        insider=trades([(d, "S", 1000.0, 50.0, False), (d, "S", 500.0, None, False)]),
    )
    assert f"最新申报 {d}" in r.message
    assert "1 笔卖出未注明价格，未计入" in r.message


# --- crowd sentiment and stablecoin supply -------------------------------------------------------------------
def senti(**kw):
    base = {
        "ticker": "X",
        "date": date(2026, 12, 15),
        "target_mean": 60.0,
        "target_high": 90.0,
        "target_low": 40.0,
        "analysts": 12,
        "short_pct": 0.05,
        "short_date": date(2026, 11, 28),
        "revisions_up": 3,
        "revisions_down": 2,
    }
    base.update(kw)
    return Sentiment(**base)


CROWD = {"above_target": 0.0, "max_short": 0.02}


def test_crowd_optimism_hit_near_ok():
    r = run("crowd_optimism", CROWD, sentiment=senti(target_mean=48.0, short_pct=0.015))
    assert r.state == "hit" and "截至 2026-12-15" in r.message and "12 位分析师" in r.message
    assert run("crowd_optimism", CROWD, sentiment=senti(target_mean=48.0)).state == "near"
    assert (
        run("crowd_optimism", CROWD, sentiment=senti(target_mean=54.0, short_pct=0.01)).state == "near"
    )  # 93%
    assert (
        run("crowd_optimism", CROWD, sentiment=senti(short_pct=0.01)).state == "ok"
    )  # far below target: low short alone
    assert run("crowd_optimism", CROWD, sentiment=senti()).state == "ok"


def test_crowd_optimism_margin_above_target():
    f = {"above_target": 0.1, "max_short": 0.02}
    assert (
        run("crowd_optimism", f, sentiment=senti(target_mean=48.0, short_pct=0.01)).state == "near"
    )  # 50 < 52.8


def test_crowd_optimism_unknown():
    assert run("crowd_optimism", CROWD).state == "unknown"  # never fetched
    assert run("crowd_optimism", CROWD, sentiment=senti(analysts=2)).state == "unknown"
    assert run("crowd_optimism", CROWD, sentiment=senti(short_pct=None)).state == "unknown"


CUTS = {"ratio": 2.0, "min_drop": 0.03}


def test_estimate_cuts():
    f = CUTS
    big = {"eps_now": 2.35, "eps_30d": 2.62}  # −10%
    assert run("estimate_cuts", f, sentiment=senti(revisions_up=4, revisions_down=20, **big)).state == "hit"
    assert (
        run("estimate_cuts", f, sentiment=senti(revisions_up=0, revisions_down=2)).state == "near"
    )  # < 3 cuts
    assert run("estimate_cuts", f, sentiment=senti(revisions_up=3, revisions_down=4)).state == "near"
    r = run("estimate_cuts", f, sentiment=senti())
    assert r.state == "ok" and "上调 3 次、下调 2 次" in r.message
    assert run("estimate_cuts", f, sentiment=senti(revisions_down=None)).state == "unknown"
    assert run("estimate_cuts", f).state == "unknown"


def usdc(values, end=date(2026, 12, 15)):
    days = [end - timedelta(days=len(values) - 1 - i) for i in range(len(values))]
    return {"USDC": pd.Series(values, index=days, dtype=float)}


SUPPLY = {"coin": "USDC", "min": 60e9, "days": 90}


def test_stablecoin_supply_hit_after_a_full_window_below():
    r = run("stablecoin_supply", SUPPLY, supply=usdc([59e9] * 95))
    assert r.state == "hit" and "截至 2026-12-15" in r.message and "相差约 1%" in r.message


def test_stablecoin_supply_near_and_ok():
    assert run("stablecoin_supply", SUPPLY, supply=usdc([70e9] * 80 + [59e9] * 15)).state == "near"
    assert run("stablecoin_supply", SUPPLY, supply=usdc([65e9] * 95)).state == "near"  # within 10%
    assert (
        run("stablecoin_supply", SUPPLY, supply=usdc([59e9] * 30)).state == "near"
    )  # history shorter than 90 days
    r = run("stablecoin_supply", SUPPLY, supply=usdc([69e9] * 95))
    assert r.state == "ok" and "690 亿美元" in r.message


def test_stablecoin_supply_unknown_and_stale():
    assert run("stablecoin_supply", SUPPLY).state == "unknown"
    r = run("stablecoin_supply", SUPPLY, supply=usdc([69e9] * 95, end=date(2026, 11, 30)))
    assert "已 16 天没有更新" in r.message


def test_messages_are_chinese_sentences():  # last in the file: runs after the tests that fill MESSAGES
    assert len(MESSAGES) > 20
    for m in MESSAGES:
        assert re.search(r"[一-鿿]", m), m
        words = set(re.findall(r"[A-Za-z]{2,}", m)) - {"RSI", "SEC", "USDC"}
        assert not words, m


def test_estimate_cuts_small_average_move_is_only_near():
    r = run(
        "estimate_cuts", CUTS, sentiment=senti(revisions_up=1, revisions_down=4, eps_now=2.90, eps_30d=2.93)
    )
    assert r.state == "near"
    assert "平均预测 2.93 → 2.90（-1.0%）" in r.message and "下降至少 3%" in r.message


def test_estimate_cuts_without_the_average_is_never_hit():
    r = run("estimate_cuts", CUTS, sentiment=senti(revisions_up=1, revisions_down=11))
    assert r.state == "near" and "缺少平均预测" in r.message
    tiny = senti(revisions_up=1, revisions_down=11, eps_now=-0.2, eps_30d=0.004)
    assert run("estimate_cuts", CUTS, sentiment=tiny).state == "near"


def test_estimate_cuts_loss_maker_deeper_loss_is_a_drop():
    s = senti(revisions_up=0, revisions_down=5, eps_now=-1.10, eps_30d=-1.00)  # loss 10% deeper
    assert run("estimate_cuts", CUTS, sentiment=s).state == "hit"
    s = senti(revisions_up=0, revisions_down=5, eps_now=-0.90, eps_30d=-1.00)  # loss shrank
    assert run("estimate_cuts", CUTS, sentiment=s).state == "near"


def test_estimate_cuts_flat_average_reads_zero_not_minus_zero():
    r = run("estimate_cuts", CUTS, sentiment=senti(eps_now=1.9699, eps_30d=1.97))
    assert "（+0.0%）" in r.message


def lead(day: date, number: str = "") -> LeadDoc:
    return LeadDoc(
        number or f"n-{day}", day, "Rule", "Nuclear Regulatory Commission", "标题", None, "https://fr/x"
    )


WRITTEN = RedLine("NRC 挫折", None, {}, LineStatus("ok", date(2026, 12, 10), "无"))


def test_written_line_new_leads_mark_review_due():
    x = inputs(leads={"NRC 挫折": [lead(date(2026, 12, 12)), lead(date(2026, 12, 1))]})
    r = check_line(WRITTEN, x)
    assert r.state == "ok" and r.review_due and r.new_leads == 1 and len(r.leads) == 2
    assert r.message == "2026-12-10 核查：无；有 1 条新线索。"
    assert new_lead_count([r, r]) == 2


def test_leads_on_checked_day_are_not_new():
    r = check_line(WRITTEN, inputs(leads={"NRC 挫折": [lead(date(2026, 12, 10))]}))
    assert r.new_leads == 0 and not r.review_due and r.message == "2026-12-10 核查：无"


def test_unchecked_line_all_leads_new():
    line = RedLine("NRC 挫折", None, {}, None)
    r = check_line(line, inputs(leads={"NRC 挫折": [lead(date(2026, 12, 12)), lead(date(2026, 12, 1))]}))
    assert r.state == "unknown" and r.review_due and r.new_leads == 2


def test_automatic_check_ignores_leads():
    line = RedLine("NRC 挫折", "share_growth", {"max": 0.1})
    r = check_line(line, inputs(leads={"NRC 挫折": [lead(date(2026, 12, 12))]}))
    assert r.new_leads == 0 and r.leads == ()


def test_lead_fetched_after_check_is_new_even_if_published_before():
    import dataclasses

    late = dataclasses.replace(lead(date(2026, 12, 8)), found=date(2026, 12, 11))  # overlap / backfill
    seen = dataclasses.replace(lead(date(2026, 12, 7)), found=date(2026, 12, 10))  # fetched on the check day
    r = check_line(WRITTEN, inputs(leads={"NRC 挫折": [late, seen]}))
    assert r.new_leads == 1 and r.review_due and r.leads[0] == late
