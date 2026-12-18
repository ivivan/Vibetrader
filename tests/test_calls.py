import math
from datetime import date

import pandas as pd
import pytest

from vibetrader.analysis.calls import Call, find_calls, open_call_tickers, outcomes, summarize

D1, D2, D3, D4 = (date(2026, 1, d) for d in (5, 6, 7, 8))
COLUMNS = ["date", "ticker", "held", "close", "band", "weighted", "review", "move", "lines"]


def snap(day, ticker, review="继续持有", lines="[]", held=1):
    return {
        "date": day,
        "ticker": ticker,
        "held": held,
        "close": 1.0,
        "band": None,
        "weighted": None,
        "review": review,
        "move": "—",
        "lines": lines,
    }


def frame(*rows):
    return pd.DataFrame(list(rows), columns=COLUMNS)


def px(ticker, closes, start=date(2026, 1, 2)):
    days = pd.bdate_range(start, periods=len(closes)).date
    return pd.DataFrame(
        {
            "ticker": ticker,
            "date": days,
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": 1.0,
        }
    )


HIT = '[{"group":"thesis_broken","text":"X","state":"hit","review_due":false,"new_leads":0}]'


def test_call_only_on_change_and_first_snapshot():
    df = frame(snap(D1, "A"), snap(D2, "A"), snap(D3, "A", review="可以加仓"))
    assert [(c.date, c.label) for c in find_calls(df)] == [(D1, "继续持有"), (D3, "可以加仓")]


def test_dash_is_skipped_not_a_previous_label():
    df = frame(snap(D1, "A"), snap(D2, "A", review="—"), snap(D3, "A"))
    assert [(c.date, c.label) for c in find_calls(df)] == [(D1, "继续持有")]


def test_dash_first_then_label():
    df = frame(snap(D1, "A", review="—"), snap(D2, "A"))
    assert [(c.date, c.label) for c in find_calls(df)] == [(D2, "继续持有")]


def test_held_to_watched_is_new_call():
    df = frame(snap(D1, "A"), snap(D2, "A", review="继续观察", held=0))
    assert [c.label for c in find_calls(df)] == ["继续持有", "继续观察"]


def test_red_line_hit_once_and_unusable_day_skipped():
    ok = HIT.replace('"hit"', '"ok"')
    df = frame(
        snap(D1, "A", lines=ok), snap(D2, "A", lines=HIT), snap(D3, "A", lines=None), snap(D4, "A", lines=HIT)
    )
    assert [(c.date, c.kind, c.label) for c in find_calls(df) if c.kind != "review"] == [
        (D2, "thesis_broken", "X")
    ]


def test_red_line_hit_again_after_recovering():
    ok = HIT.replace('"hit"', '"ok"')
    df = frame(snap(D1, "A", lines=HIT), snap(D2, "A", lines=ok), snap(D3, "A", lines=HIT))
    assert [c.date for c in find_calls(df) if c.kind != "review"] == [D1, D3]


def test_red_line_unknown_for_a_day_is_not_a_new_call():
    unknown = HIT.replace('"hit"', '"unknown"')
    df = frame(snap(D1, "A", lines=HIT), snap(D2, "A", lines=unknown), snap(D3, "A", lines=HIT))
    assert [c.date for c in find_calls(df) if c.kind != "review"] == [D1]


def test_red_line_unknown_first_then_hit_counts():
    unknown = HIT.replace('"hit"', '"unknown"')
    df = frame(snap(D1, "A", lines=unknown), snap(D2, "A", lines=HIT))
    assert [c.date for c in find_calls(df) if c.kind != "review"] == [D2]


def test_red_line_already_hit_on_first_snapshot_counts():
    hit = HIT.replace("thesis_broken", "overheat").replace('"X"', '"Y"')
    assert [(c.kind, c.label) for c in find_calls(frame(snap(D1, "A", lines=hit))) if c.kind != "review"] == [
        ("overheat", "Y")
    ]


def test_find_calls_empty():
    assert find_calls(frame()) == []


def test_outcomes_excess_over_21_days():
    prices = pd.concat([px("A", [100] + [110] * 70), px("QQQ", [100] + [105] * 70)])
    out = outcomes([Call(date(2026, 1, 2), "A", "review", "可以加仓")], prices)
    r = out.iloc[0]
    assert r.status_21 == "到期" and r.ex_21 == pytest.approx(0.05) and r.status_63 == "到期"
    assert r.start == 100


def test_outcomes_not_matured_and_no_data():
    prices = pd.concat([px("A", [100] * 10), px("QQQ", [100] * 10)])
    out = outcomes(
        [
            Call(date(2026, 1, 2), "A", "review", "继续持有"),
            Call(date(2026, 1, 2), "B", "review", "继续持有"),
            Call(date(2026, 1, 3), "A", "review", "继续持有"),  # a Saturday: not a market day
        ],
        prices,
    )
    assert list(out.status_21) == ["未到期", "无数据", "无数据"]
    assert out.ex_21.isna().all()


def test_outcomes_use_store_closes_not_snapshot():
    # the store holds adjusted closes (a 2:1 split already applied); the call's start is the adjusted close
    prices = pd.concat([px("A", [50] + [55] * 70), px("QQQ", [100] * 71)])
    out = outcomes([Call(date(2026, 1, 2), "A", "review", "可以加仓")], prices)
    assert out.iloc[0].ex_21 == pytest.approx(0.10)


def test_superseded_marks_older_call():
    prices = pd.concat([px("A", [100] * 80), px("QQQ", [100] * 80)])
    calls = [
        Call(date(2026, 1, 2), "A", "review", "可以加仓"),
        Call(date(2026, 1, 9), "A", "review", "继续持有"),
    ]
    out = outcomes(calls, prices)
    assert out.iloc[0].superseded == date(2026, 1, 9) and out.iloc[1].superseded is None


def test_summarize_hides_averages_under_five():
    out = pd.DataFrame(
        {
            "kind": "review",
            "label": ["可以加仓"] * 4,
            "status_21": "到期",
            "ex_21": 0.1,
            "status_63": "未到期",
            "ex_63": float("nan"),
        }
    )
    row = summarize(out, ("review",)).iloc[0]
    assert row.calls == 4 and row.matured_21 == 4 and math.isnan(row.avg_21)
    assert row.note == "样本太少（4 次），还不能下结论"


def test_summarize_averages_and_beats_with_five():
    out = pd.DataFrame(
        {
            "kind": "review",
            "label": ["可以加仓"] * 5,
            "status_21": "到期",
            "ex_21": [0.1, -0.1, 0.2, 0.05, 0.0],
            "status_63": "未到期",
            "ex_63": float("nan"),
        }
    )
    row = summarize(out, ("review",)).iloc[0]
    assert row.avg_21 == pytest.approx(0.05) and row.beat_21 == 3 and row.note == "3 个月样本太少（0 次）"


def test_summarize_counts_no_data():
    out = pd.DataFrame(
        {
            "kind": "review",
            "label": ["可以加仓"] * 3,
            "status_21": ["到期", "无数据", "未到期"],
            "ex_21": [0.1, float("nan"), float("nan")],
            "status_63": ["无数据", "无数据", "未到期"],
            "ex_63": float("nan"),
        }
    )
    row = summarize(out, ("review",)).iloc[0]
    assert row.no_data_21 == 1 and row.no_data_63 == 2


def test_summarize_notes_second_horizon_too_few():
    out = pd.DataFrame(
        {
            "kind": "review",
            "label": ["可以加仓"] * 5,
            "status_21": "到期",
            "ex_21": 0.1,
            "status_63": ["到期", "到期", "未到期", "未到期", "未到期"],
            "ex_63": [0.1, 0.1, float("nan"), float("nan"), float("nan")],
        }
    )
    row = summarize(out, ("review",)).iloc[0]
    assert row.avg_21 == pytest.approx(0.1) and math.isnan(row.avg_63)
    assert row.note == "3 个月样本太少（2 次）"


def test_summarize_red_lines_group_by_kind():
    out = pd.DataFrame(
        {
            "kind": ["overheat", "thesis_broken", "review"],
            "label": ["X", "Y", "继续持有"],
            "status_21": "未到期",
            "ex_21": float("nan"),
            "status_63": "未到期",
            "ex_63": float("nan"),
        }
    )
    s = summarize(out, ("overheat", "thesis_broken"))
    assert list(s["group"]) == ["overheat", "thesis_broken"] and list(s["calls"]) == [1, 1]


def test_open_call_tickers():
    df = frame(snap(date(2026, 1, 2), "A"), snap(date(2026, 1, 2), "B"))
    assert open_call_tickers(df, list(pd.bdate_range("2026-01-02", periods=40).date)) == {"A", "B"}
    assert open_call_tickers(df, list(pd.bdate_range("2026-01-02", periods=70).date)) == set()
    assert open_call_tickers(frame(), []) == set()
