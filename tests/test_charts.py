from datetime import date

import pandas as pd
import pytest

from vibetrader import charts

D = date.fromisoformat


def _bars(n=60):
    import numpy as np

    from vibetrader.analysis.technicals import add_technicals

    close = np.linspace(100, 130, n)
    days = pd.bdate_range("2026-01-01", periods=n).date
    return add_technicals(
        pd.DataFrame(
            {
                "ticker": "T",
                "date": days,
                "open": close - 1,
                "high": close + 2,
                "low": close - 2,
                "close": close,
                "volume": 1000.0,
            }
        )
    )


TRADES = pd.DataFrame(
    {
        "date": [D("2026-01-02"), D("2026-01-05")],
        "action": ["BUY", "SELL"],
        "shares": [10, 5],
        "price": [100.0, 110.0],
        "strategy": ["swing", "swing"],
    }
)


def test_candlestick_chart_panels_and_markers():
    fig = charts.candlestick_chart(_bars(), TRADES)
    types = [t.type for t in fig.data]
    assert "candlestick" in types and "bar" in types
    names = [t.name for t in fig.data]
    for name in ("Buy", "Sell", "Volume", "RSI(14)", "MACD", "Signal"):
        assert name in names
    buy = next(t for t in fig.data if t.name == "Buy")
    assert list(buy.y) == [100.0] and buy.marker.symbol == "triangle-up"
    assert next(t for t in fig.data if t.name == "RSI(14)").yaxis == "y3"


def test_candlestick_overlay_toggles():
    on = [t.name for t in charts.candlestick_chart(_bars(), TRADES, show_ma=True, show_bb=True).data]
    off = [t.name for t in charts.candlestick_chart(_bars(), TRADES, show_ma=False, show_bb=False).data]
    assert "50-day avg" in on and "Bollinger upper" in on
    assert "50-day avg" not in off and "Bollinger upper" not in off


def test_candlestick_without_trades():
    empty = pd.DataFrame(columns=["date", "action", "shares", "price", "strategy"])
    names = [t.name for t in charts.candlestick_chart(_bars(5), empty).data]
    assert "Buy" not in names and "Price" in names


def test_account_chart_rebased_to_100():
    history = pd.DataFrame(
        {"date": [D("2026-01-02"), D("2026-01-05"), D("2026-01-06")], "total": [1000.0, 1100.0, 1050.0]}
    )
    bench = pd.DataFrame(
        {
            "ticker": ["SPY"] * 3,
            "date": [D("2025-12-31"), D("2026-01-02"), D("2026-01-05")],
            "close": [390.0, 400.0, 404.0],
        }
    )
    fig = charts.account_chart(history, bench)
    for trace in fig.data:
        assert trace.y[0] == pytest.approx(100)
    acct = next(t for t in fig.data if t.name == "Account")
    assert acct.y[1] == pytest.approx(110)


def test_allocation_chart_bars():
    alloc = pd.DataFrame({"label": ["AAPL", "Cash"], "market_value": [3.0, 1.0], "weight": [0.75, 0.25]})
    fig = charts.allocation_chart(alloc)
    assert fig.data[0].orientation == "h" and list(fig.data[0].x) == [0.75, 0.25]


def test_candlestick_marks_earnings_dates_in_range():
    b = _bars()
    inside, outside = b["date"].iloc[10], D("2030-01-01")
    fig = charts.candlestick_chart(b, TRADES, earnings_dates=[inside, outside])
    marks = [s for s in fig.layout.shapes if s.type == "line" and str(s.x0) == str(inside)]
    assert len(marks) == 1
    assert not [s for s in fig.layout.shapes if str(s.x0) == str(outside)]
    assert any(a.text == "E" for a in fig.layout.annotations)


def test_valuation_bands_chart():
    from pathlib import Path

    from vibetrader.valuation.engine import evaluate
    from vibetrader.valuation.params import load_valuation

    vf = load_valuation(Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml")
    r = evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 22))
    fig = charts.valuation_bands_chart(r)
    names = [t.name for t in fig.data]
    assert names == ["熊市", "基准", "牛市", "现价"]
    assert fig.data[1].x[0] == pytest.approx(45.714, abs=1e-3)
    assert fig.data[3].x[0] == 72.0
    assert len(fig.layout.shapes) == len(r.bands)
    assert fig.layout.xaxis.range[1] > 150  # open-ended top band still visible


def test_valuation_bands_chart_without_price():
    from pathlib import Path

    from vibetrader.valuation.engine import evaluate
    from vibetrader.valuation.params import load_valuation

    vf = load_valuation(Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml")
    vf.price = None
    fig = charts.valuation_bands_chart(evaluate(vf, None, None, date(2026, 9, 22)))
    assert [t.name for t in fig.data] == ["熊市", "基准", "牛市"]


def test_valuation_bands_chart_labels_ranges_and_values():
    from pathlib import Path

    from vibetrader.valuation.engine import evaluate
    from vibetrader.valuation.params import load_valuation

    vf = load_valuation(Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml")
    fig = charts.valuation_bands_chart(evaluate(vf, 72.0, date(2026, 9, 22), date(2026, 9, 22)))
    texts = [a.text for a in fig.layout.annotations]
    assert "需验证区间<br>$65–$85" in texts and "明显悲观<br>$40 以下" in texts
    assert fig.data[0].text[0] == "熊市 $14" and fig.data[3].text[0] == "现价 $72.00"
