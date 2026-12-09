from datetime import date

import pytest

from vibetrader.ledger.positions import (
    adjust_for_splits,
    cash_as_of,
    net_cash_flow_on,
    positions_as_of,
    realized_pnl_as_of,
)
from vibetrader.models import Action, LedgerError, Split, Trade

_row = iter(range(1, 10_000))


def t(d, action, ticker=None, shares=None, price=None, amount=None, fees=0, strategy=""):
    return Trade(
        date.fromisoformat(d), Action(action), ticker, shares, price, amount, fees, strategy, row=next(_row)
    )


def test_average_cost_and_realized():
    tr = [
        t("2026-01-02", "BUY", "AAPL", 10, 100),
        t("2026-01-03", "BUY", "AAPL", 10, 120, fees=2),
        t("2026-01-04", "SELL", "AAPL", 5, 130, fees=1),
    ]
    p = positions_as_of(tr, date(2026, 1, 4))["AAPL"]
    assert p.shares == 15 and p.avg_cost == pytest.approx(110.1)
    assert p.realized_pnl == pytest.approx(5 * (130 - 110.1) - 1)


def test_as_of_excludes_later_trades():
    tr = [
        t("2026-01-02", "BUY", "AAPL", 10, 100),
        t("2026-01-03", "BUY", "AAPL", 10, 120),
        t("2026-01-04", "SELL", "AAPL", 5, 130),
    ]
    p = positions_as_of(tr, date(2026, 1, 3))["AAPL"]
    assert p.shares == 20 and p.realized_pnl == 0


def test_close_and_reopen_resets_cost():
    tr = [
        t("2026-01-02", "BUY", "AAPL", 10, 100, strategy="swing"),
        t("2026-01-03", "SELL", "AAPL", 10, 150),
        t("2026-01-04", "BUY", "AAPL", 5, 200, strategy="long-term"),
    ]
    p = positions_as_of(tr, date(2026, 1, 4))["AAPL"]
    assert p.shares == 5 and p.avg_cost == pytest.approx(200)
    assert p.strategies == ("long-term",)
    assert p.realized_pnl == pytest.approx(500)


def test_closed_position_absent_but_realized_kept():
    tr = [t("2026-01-02", "BUY", "AAPL", 10, 100), t("2026-01-03", "SELL", "AAPL", 10, 150)]
    assert "AAPL" not in positions_as_of(tr, date(2026, 1, 3))
    assert realized_pnl_as_of(tr, date(2026, 1, 3))["AAPL"] == pytest.approx(500)


def test_oversell_raises_with_row():
    sell = t("2026-01-03", "SELL", "AAPL", 11, 150)
    with pytest.raises(LedgerError) as e:
        positions_as_of([t("2026-01-02", "BUY", "AAPL", 10, 100), sell], date(2026, 1, 3))
    assert e.value.row == sell.row and "AAPL" in e.value.message


def test_sell_without_holding_raises():
    with pytest.raises(LedgerError):
        positions_as_of([t("2026-01-02", "SELL", "AAPL", 1, 100)], date(2026, 1, 2))


def test_strategies_first_seen_order():
    tr = [
        t("2026-01-02", "BUY", "AAPL", 1, 100, strategy="swing"),
        t("2026-01-03", "BUY", "AAPL", 1, 100, strategy="earnings"),
        t("2026-01-04", "BUY", "AAPL", 1, 100, strategy="swing"),
        t("2026-01-05", "BUY", "AAPL", 1, 100),
    ]
    assert positions_as_of(tr, date(2026, 1, 5))["AAPL"].strategies == ("swing", "earnings")


def test_cash():
    tr = [
        t("2026-01-02", "DEPOSIT", amount=10000),
        t("2026-01-03", "BUY", "AAPL", 10, 100, fees=1),
        t("2026-01-04", "SELL", "AAPL", 5, 120, fees=1),
        t("2026-01-05", "WITHDRAW", amount=500),
    ]
    assert cash_as_of(tr, date(2026, 1, 5)) == pytest.approx(9098)
    assert cash_as_of(tr, date(2026, 1, 3)) == pytest.approx(8999)


def test_net_cash_flow_on():
    tr = [
        t("2026-01-02", "DEPOSIT", amount=1000),
        t("2026-01-02", "WITHDRAW", amount=200),
        t("2026-01-02", "BUY", "AAPL", 1, 100),
    ]
    assert net_cash_flow_on(tr, date(2026, 1, 2)) == pytest.approx(800)
    assert net_cash_flow_on(tr, date(2026, 1, 3)) == 0


def test_split_adjusts_earlier_trades_only():
    tr = [t("2024-06-03", "BUY", "NVDA", 10, 1200), t("2024-06-12", "BUY", "NVDA", 10, 125)]
    adj = adjust_for_splits(tr, [Split("NVDA", date(2024, 6, 10), 10.0)])
    assert (adj[0].shares, adj[0].price) == (100, 120) and adj[1] == tr[1]


def test_split_other_ticker_untouched():
    tr = [t("2024-06-03", "BUY", "AAPL", 10, 200), t("2024-06-03", "DEPOSIT", amount=5)]
    assert adjust_for_splits(tr, [Split("NVDA", date(2024, 6, 10), 10.0)]) == tr
