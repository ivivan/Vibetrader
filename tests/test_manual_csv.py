from datetime import date

import pytest

from vibetrader.importers.manual_csv import ManualCsvImporter, load_watchlist
from vibetrader.models import Action, LedgerError, Trade

HEADER = "date,action,ticker,shares,price,amount,fees,strategy,account,note\n"


def write(tmp_path, *rows):
    p = tmp_path / "trades.csv"
    p.write_text(HEADER + "".join(r + "\n" for r in rows), encoding="utf-8")
    return p


def test_reads_buy_and_deposit(tmp_path):
    p = write(
        tmp_path, "2026-01-02,DEPOSIT,,,,10000,,,ibkr,", "2026-01-05,BUY,AAPL,10,150,,1,swing,ibkr,first"
    )
    trades = ManualCsvImporter().read(p)
    assert [t.action for t in trades] == [Action.DEPOSIT, Action.BUY]
    assert trades[0].amount == 10000 and trades[0].ticker is None
    assert trades[1] == Trade(
        date(2026, 1, 5), Action.BUY, "AAPL", 10, 150, None, 1.0, "swing", "ibkr", "first", row=2
    )


def test_normalizes_messy_rows(tmp_path):
    p = write(tmp_path, "2026-01-05, buy , aapl ,10,150,,,,,")
    t = ManualCsvImporter().read(p)[0]
    assert (t.action, t.ticker, t.fees, t.strategy, t.account, t.note) == (
        Action.BUY,
        "AAPL",
        0.0,
        "",
        "",
        "",
    )


def test_sorted_by_date(tmp_path):
    p = write(
        tmp_path,
        "2026-01-05,BUY,MSFT,1,1,,,,,",
        "2026-01-02,BUY,AAPL,1,1,,,,,",
        "2026-01-05,BUY,NVDA,1,1,,,,,",
    )
    assert [t.ticker for t in ManualCsvImporter().read(p)] == ["AAPL", "MSFT", "NVDA"]


@pytest.mark.parametrize(
    "row,msg",
    [
        ("2026-01-05,HOLD,AAPL,1,1,,,,,", "unknown action"),
        ("2026-01-05,BUY,,1,1,,,,,", "ticker"),
        ("2026-01-05,BUY,AAPL,,1,,,,,", "shares"),
        ("2026-01-05,BUY,AAPL,1,,,,,,", "price"),
        ("2026-01-05,DEPOSIT,,,,,,,,", "amount"),
        ("2026-13-05,BUY,AAPL,1,1,,,,,", "date"),
        ("2026-01-05,BUY,AAPL,-1,1,,,,,", "shares"),
        ("2026-01-05,BUY,AAPL,abc,1,,,,,", "shares"),
    ],
)
def test_invalid_row_raises_with_row_number(tmp_path, row, msg):
    p = write(tmp_path, row)
    with pytest.raises(LedgerError) as e:
        ManualCsvImporter().read(p)
    assert e.value.row == 1 and msg in e.value.message
    assert str(e.value).startswith("row 1:")


def test_excel_style_file_loads(tmp_path):
    p = tmp_path / "trades.csv"
    text = (
        "Date, Action ,Ticker,Shares,Price,Amount,Fees,Strategy,Account,Note\r\n"
        '2026-01-02,DEPOSIT,,,,"$10,000.00",,,,café\r\n'
        ",,,,,,,,,\r\n"
        "2026-01-05,BUY,AAPL,10,$150.25,,,,,\r\n"
    )
    p.write_bytes(text.encode("cp1252"))
    trades = ManualCsvImporter().read(p)
    assert [t.action for t in trades] == [Action.DEPOSIT, Action.BUY]
    assert trades[0].amount == 10000 and trades[0].note == "café"
    assert trades[1].price == 150.25 and trades[1].row == 3


def test_missing_column_named(tmp_path):
    p = tmp_path / "trades.csv"
    p.write_text("when,action,ticker\n2026-01-02,BUY,AAPL\n", encoding="utf-8")
    with pytest.raises(LedgerError) as e:
        ManualCsvImporter().read(p)
    assert "date" in e.value.message and "column" in e.value.message


def test_load_watchlist(tmp_path):
    p = tmp_path / "watchlist.csv"
    p.write_text("ticker,note\nmsft,x\nMSFT,y\n nvda ,\n", encoding="utf-8")
    assert load_watchlist(p) == ["MSFT", "NVDA"]


def test_load_watchlist_missing_file(tmp_path):
    assert load_watchlist(tmp_path / "nope.csv") == []
