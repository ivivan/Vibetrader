import math
from datetime import date

import pandas as pd
import pytest

from vibetrader.ledger.holdings import (
    POSITION_COLUMNS,
    Book,
    account_value,
    adjust_holdings_for_splits,
    positions_frame,
    read_holdings,
)
from vibetrader.models import LedgerError, Split

D = date.fromisoformat
HEADER = "ticker,shares,avg_cost,sector,account,updated,note\n"


def write(tmp_path, body: str, raw: bytes | None = None):
    path = tmp_path / "holdings.csv"
    if raw is not None:
        path.write_bytes(raw)
    else:
        path.write_text(HEADER + body, encoding="utf-8")
    return path


def px(data: dict[str, dict[str, float]]) -> pd.DataFrame:
    rows = [
        {"ticker": t, "date": D(d), "open": c, "high": c, "low": c, "close": c, "volume": 1.0}
        for t, series in data.items()
        for d, c in series.items()
    ]
    return pd.DataFrame(rows).sort_values(["ticker", "date"]).reset_index(drop=True)


def test_reads_rows_and_cash(tmp_path):
    book = read_holdings(
        write(
            tmp_path,
            "CRCL,330,106.13,金融科技,Tiger,2026-12-16,\nRKLB,450,73.76,航天,Tiger,2026-12-16,\n"
            "CASH,538.07,,现金,Tiger,2026-12-16,\n",
        )
    )
    assert [h.ticker for h in book.holdings] == ["CRCL", "RKLB"]
    crcl = book.holdings[0]
    assert (crcl.shares, crcl.avg_cost, crcl.sector, crcl.accounts) == (330, 106.13, "金融科技", ("Tiger",))
    assert crcl.updated == D("2026-12-16")
    assert book.cash == pytest.approx(538.07)


def test_excel_formats(tmp_path):
    text = HEADER + 'aapl,10,"$1,234.50",科技,A,12/16/2026,\n' + "cash,100,,,A,,\n" + ",,,,,,\n"
    book = read_holdings(write(tmp_path, "", raw=text.encode("utf-8-sig")))
    assert book.holdings[0].ticker == "AAPL" and book.holdings[0].avg_cost == 1234.5
    assert book.holdings[0].updated == D("2026-12-16") and book.cash == 100


def test_same_ticker_two_accounts_merged(tmp_path):
    book = read_holdings(write(tmp_path, "X,100,10,,A,2026-01-02,\nX,300,20,,B,2026-02-02,\n"))
    (x,) = book.holdings
    assert x.shares == 400 and x.avg_cost == pytest.approx(17.5) and x.accounts == ("A", "B")
    assert x.updated == D("2026-02-02")  # the latest change


def test_two_cash_rows_summed(tmp_path):
    assert read_holdings(write(tmp_path, "CASH,100,,,A,,\nCASH,50.5,,,B,,\n")).cash == 150.5


@pytest.mark.parametrize(
    "row,needle",
    [
        (",10,5,,A,,", "ticker"),
        ("X,abc,5,,A,,", "shares"),
        ("X,10,5,,A,2026-13-40,", "updated"),
        ("X,10,,,A,,", "avg_cost"),
        ("X,-1,5,,A,,", "shares"),
    ],
)
def test_errors_name_the_row(tmp_path, row, needle):
    with pytest.raises(LedgerError) as e:
        read_holdings(write(tmp_path, "OK,1,1,,A,,\n" + row + "\n"))
    assert e.value.row == 2 and needle in e.value.message


def test_missing_columns(tmp_path):
    path = tmp_path / "holdings.csv"
    path.write_text("ticker,price\nX,1\n", encoding="utf-8")
    with pytest.raises(LedgerError, match="shares"):
        read_holdings(path)


def test_split_after_updated_only(tmp_path):
    book = read_holdings(write(tmp_path, "X,10,400,,A,2026-01-05,\nY,10,400,,A,2026-01-05,\n"))
    splits = [Split("X", D("2026-02-01"), 4.0), Split("Y", D("2026-01-05"), 4.0)]
    x, y = adjust_holdings_for_splits(book, splits).holdings
    assert (x.shares, x.avg_cost) == (40, 100)
    assert (y.shares, y.avg_cost) == (10, 400)  # split on the updated day: already in the broker's numbers


PRICES = px({"AAPL": {"2026-01-05": 100, "2026-01-06": 110}, "MSFT": {"2026-01-05": 200, "2026-01-06": 190}})


def book_of(tmp_path, cash="1000"):
    return read_holdings(write(tmp_path, f"AAPL,10,90,科技,A,,\nMSFT,5,200,科技,A,,\nCASH,{cash},,,A,,\n"))


def test_positions_frame_values(tmp_path):
    df = positions_frame(book_of(tmp_path), PRICES, D("2026-01-06")).set_index("ticker")
    assert list(df.reset_index().columns) == POSITION_COLUMNS
    a = df.loc["AAPL"]
    assert a["market_value"] == 1100 and a["day_pnl"] == 100 and a["day_change_pct"] == pytest.approx(0.1)
    assert a["unrealized_pnl"] == 200 and a["unrealized_pct"] == pytest.approx(200 / 900)
    assert a["weight"] == pytest.approx(1100 / (1100 + 950 + 1000))  # cash counts in the account
    assert df.loc["MSFT", "day_pnl"] == -50 and not a["stale"] and a["sector"] == "科技"


def test_missing_price_makes_weight_and_total_nan(tmp_path):
    prices = PRICES[PRICES["ticker"] == "AAPL"]
    df = positions_frame(book_of(tmp_path), prices, D("2026-01-06")).set_index("ticker")
    assert math.isnan(df.loc["MSFT", "close"]) and df["weight"].isna().all() and df.loc["MSFT", "stale"]
    assert math.isnan(account_value(book_of(tmp_path), prices, D("2026-01-06"))["total"])


def test_account_value_day_change(tmp_path):
    v = account_value(book_of(tmp_path), PRICES, D("2026-01-06"))
    assert v["invested"] == 2050 and v["cash"] == 1000 and v["total"] == 3050
    assert v["day_change"] == 50 and v["day_change_pct"] == pytest.approx(50 / 3000)


def test_empty_book():
    v = account_value(Book([], 0.0), PRICES, D("2026-01-06"))
    assert v["total"] == 0 and v["day_change"] == 0
    assert positions_frame(Book([], 0.0), PRICES, D("2026-01-06")).empty


def test_split_applies_per_account_row_before_merging(tmp_path):
    # one account entered before the 10:1 split, the other after it
    book = read_holdings(write(tmp_path, "NVDA,10,947.80,,a,2024-05-20,\nNVDA,50,120,,b,2024-07-01,\n"))
    (h,) = adjust_holdings_for_splits(book, [Split("NVDA", D("2024-06-10"), 10.0)]).holdings
    assert h.shares == pytest.approx(150)
    assert h.avg_cost == pytest.approx((10 * 947.80 + 50 * 120) / 150)


def test_row_without_date_is_never_split_adjusted_when_merged(tmp_path):
    book = read_holdings(write(tmp_path, "X,10,100,,a,,\nX,10,100,,b,2026-01-05,\n"))
    (h,) = adjust_holdings_for_splits(book, [Split("X", D("2026-02-01"), 2.0)]).holdings
    assert h.shares == pytest.approx(30)  # 10 untouched + 10 × 2


def test_zero_share_row_is_skipped(tmp_path):
    # sold out: the owner types 0 instead of deleting the row
    book = read_holdings(write(tmp_path, "AAPL,0,,科技,a,2026-01-05,\nMSFT,5,200,,a,,\n"))
    assert [h.ticker for h in book.holdings] == ["MSFT"]


def test_book_date_is_the_newest_row_date_including_cash(tmp_path):
    book = read_holdings(write(tmp_path, "A,1,1,,a,2026-01-02,\nB,1,1,,a,,\nCASH,5,,,a,1/8/2026,\n"))
    assert book.updated == D("2026-01-08")
    assert read_holdings(write(tmp_path, "A,1,1,,a,,\n")).updated is None
