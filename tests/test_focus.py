from dataclasses import replace

import pandas as pd
import pytest

from vibetrader.analysis.focus import LineState, StockState, compare, data_line, data_problems, status_kind
from vibetrader.models import HolderAlert


def S(ticker, held=True, band="基准区间", review="继续持有", move="—", lines=(), close=10.0, weighted=12.0):
    return StockState(ticker, held, close, band, weighted, review, move, lines)


def texts(entry):
    return [i.text for i in entry.items]


def test_no_baseline_lists_only_earnings():
    out = compare([S("AAA"), S("BBB")], None, {"AAA": (3, "before open"), "BBB": (9, "after close")})
    assert [(e.ticker, texts(e)) for e in out] == [("AAA", ["3 天后发布财报（盘前）"])]
    assert out[0].icon == "⚪"


def test_earnings_today_and_unknown_timing():
    out = compare(
        [S("A"), S("B")], [S("A"), S("B")], {"A": (0, "after close"), "B": (5, "time not announced")}
    )
    assert {e.ticker: texts(e) for e in out} == {"A": ["今天发布财报（盘后）"], "B": ["5 天后发布财报"]}


def test_nothing_changed_is_empty():
    assert compare([S("AAA")], [S("AAA")], {}) == []


def test_red_line_newly_hit_is_first_and_red():
    hit = (LineState("thesis_broken", "收入下降", "hit"),)
    ok = (LineState("thesis_broken", "收入下降", "ok"),)
    out = compare(
        [S("BBB", band="需验证"), S("AAA", lines=hit, review="考虑减仓")],
        [S("BBB"), S("AAA", lines=ok)],
        {},
    )
    assert out[0].ticker == "AAA" and out[0].icon == "🔴"
    assert texts(out[0]) == ["论文红线越线：「收入下降」", "建议 继续持有 → 考虑减仓"]
    assert out[1].icon == "🟠" and texts(out[1]) == ["价格带 基准区间 → 需验证"]


@pytest.mark.parametrize(
    "before,now,text",
    [
        ("ok", "near", "论文红线接近：「X」"),
        ("unknown", "near", "论文红线接近：「X」"),
        ("hit", "near", "红线从越线回到接近：「X」"),
        ("hit", "ok", "红线解除：「X」"),
        ("near", "ok", "红线解除：「X」"),
        ("hit", "unknown", "红线无法检查：「X」（缺少数据）"),
        ("near", "unknown", "红线无法检查：「X」（缺少数据）"),
    ],
)
def test_line_state_table(before, now, text):
    out = compare(
        [S("A", lines=(LineState("thesis_broken", "X", now),))],
        [S("A", lines=(LineState("thesis_broken", "X", before),))],
        {},
    )
    assert texts(out[0]) == [text] and out[0].icon == "🟡"


def test_overheat_hit_wording():
    out = compare(
        [S("A", lines=(LineState("overheat", "X", "hit"),))],
        [S("A", lines=(LineState("overheat", "X", "ok"),))],
        {},
    )
    assert texts(out[0]) == ["过热红线越线：「X」"]


@pytest.mark.parametrize("before,now", [("ok", "unknown"), ("unknown", "ok")])
def test_line_state_not_listed(before, now):
    assert (
        compare(
            [S("A", lines=(LineState("overheat", "X", now),))],
            [S("A", lines=(LineState("overheat", "X", before),))],
            {},
        )
        == []
    )


def test_review_due_and_new_leads():
    a = LineState("thesis_broken", "X", "ok")
    b = LineState("thesis_broken", "X", "ok", review_due=True, new_leads=3)
    out = compare([S("A", lines=(b,))], [S("A", lines=(a,))], {})
    assert texts(out[0]) == ["待复核：「X」（有 3 条新线索）"]


def test_new_leads_alone():
    a = LineState("thesis_broken", "X", "ok", review_due=True, new_leads=1)
    b = LineState("thesis_broken", "X", "ok", review_due=True, new_leads=4)
    out = compare([S("A", lines=(b,))], [S("A", lines=(a,))], {})
    assert texts(out[0]) == ["新线索：「X」（4 条）"]


def test_bought_skips_review_comparison():
    out = compare([S("A", held=True, review="继续持有")], [S("A", held=False, review="继续观察")], {})
    assert texts(out[0]) == ["新买入"]
    out = compare([S("A", held=False, review="继续观察")], [S("A", held=True, review="继续持有")], {})
    assert texts(out[0]) == ["已不再持有"]


def test_added_removed_and_move():
    out = compare([S("NEW"), S("A", move="个股 -5.7% · 有公告")], [S("A"), S("OLD", held=False)], {})
    assert {e.ticker: texts(e) for e in out} == {
        "A": ["异动 个股 -5.7% · 有公告"],
        "NEW": ["新加入总览"],
        "OLD": ["不再出现在总览"],
    }


def test_new_line_already_hit_counts_other_new_lines_do_not():
    out = compare(
        [S("A", lines=(LineState("overheat", "新线", "hit"), LineState("overheat", "另一条", "near")))],
        [S("A", lines=())],
        {},
    )
    assert texts(out[0]) == ["过热红线越线：「新线」"]


def test_unusable_or_removed_file():
    had = (LineState("thesis_broken", "X", "hit"), LineState("thesis_broken", "Y", "near"))
    out = compare([S("A", lines=None), S("B", lines=())], [S("A", lines=had), S("B", lines=had)], {})
    assert {e.ticker: texts(e) for e in out} == {"A": ["红线文件有误"], "B": ["红线文件已删除"]}


def test_band_lost_is_listed_not_crash():
    out = compare([S("A", band=None, weighted=None, review="—")], [S("A")], {})
    assert texts(out[0]) == ["建议 继续持有 → —", "价格带 基准区间 → —"]


def test_held_before_watched_at_same_priority():
    out = compare(
        [S("A", held=False, move="大盘带动"), S("Z", move="大盘带动")], [S("A", held=False), S("Z")], {}
    )
    assert [e.ticker for e in out] == ["Z", "A"]


def test_data_problems_latest_update_and_tracked_only():
    st = pd.DataFrame(
        {
            "ticker": ["TEM", "CRCL leads", "OLD", "SEC filings", "TEM earnings", "QQQ"],
            "last_fetch_at": [
                "2026-12-18T17:00:00",
                "2026-12-18T17:05:00",
                "2026-12-18T17:00:00",
                "2026-12-18T17:00:00",
                "2026-12-10T17:00:00",
                "2026-12-18T17:00:00",
            ],
            "ok": [False, False, False, False, False, True],
        }
    )
    probs = data_problems(st, {"TEM", "CRCL", "QQQ"})
    assert probs == ["TEM 价格", "CRCL 线索", "SEC 联系人未设置"]
    assert data_line(probs) == "数据：TEM 价格、CRCL 线索、SEC 联系人未设置获取失败（见 数据状态）"
    assert data_line([]) is None


def test_data_problems_empty_status():
    assert data_problems(pd.DataFrame(columns=["ticker", "last_fetch_at", "ok"]), {"A"}) == []


def test_status_kind_moved():
    assert status_kind("SEC filings") == "setup"
    assert status_kind("RKLB filings") == "filings"
    assert status_kind("RKLB") == "prices"


# --- big-holder alerts ------------------------------------------------------------------------------------------

EXIT = HolderAlert("acc-1", "机构减持：FMR LLC 降到 3.8%（5% 以下，事件日 2026-09-30）")


def test_new_holder_alert_is_listed():
    out = compare([replace(S("NOK"), holder_alerts=(EXIT,))], [replace(S("NOK"), holder_alerts=())], {})
    assert [(e.ticker, texts(e)) for e in out] == [("NOK", [EXIT.text])]


def test_holder_alert_comes_after_review_due_and_before_moves():
    due = (LineState("thesis_broken", "X", "ok", True),)
    before = replace(S("NOK", lines=(LineState("thesis_broken", "X", "ok"),)), holder_alerts=())
    now = replace(S("NOK", lines=due, move="个股 -5.0%"), holder_alerts=(EXIT,))
    assert texts(compare([now], [before], {})[0]) == ["待复核：「X」", EXIT.text, "异动 个股 -5.0%"]


def test_known_holder_alert_is_not_repeated():
    assert (
        compare([replace(S("NOK"), holder_alerts=(EXIT,))], [replace(S("NOK"), holder_alerts=(EXIT,))], {})
        == []
    )


def test_no_holder_items_when_baseline_predates_feature():
    assert (
        compare([replace(S("NOK"), holder_alerts=(EXIT,))], [S("NOK")], {}) == []
    )  # baseline holder_alerts None


def test_old_filing_is_not_news_when_a_stock_starts_being_tracked():
    from datetime import date

    old = HolderAlert("acc-old", EXIT.text, date(2026, 5, 6))
    fresh = HolderAlert("acc-new", "机构减持：Vanguard 9.1% → 7.6%", date(2026, 12, 10))
    out = compare(
        [replace(S("NOK"), holder_alerts=(old, fresh))],
        [replace(S("NOK"), holder_alerts=())],  # untracked before: nothing was known
        {},
        baseline_day=date(2026, 12, 17),
    )
    assert [texts(e) for e in out] == [[fresh.text]]  # filed months ago → not today's news
