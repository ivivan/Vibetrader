# Holdings snapshot instead of a trade log — design

## Intent

The tool is about what the owner holds now, not about every buy and sell. Keeping a trade log is a chore. Many
positions were built over a year of trades, the broker already folds fees into the average cost, and the strategy tag
is unused. The owner wants one row per stock with the total position to date, plus the cash balance, and an
allocation view by industry instead of by strategy.

## Decisions (approved by the owner in conversation)

- **`data/holdings.csv` replaces `trades.csv`** as the app's input. Columns:
  `ticker,shares,avg_cost,sector,account,updated,note`.
  - One row per stock and account. The same ticker in two accounts → two rows, merged: shares summed, cost
    weighted.
  - The last row is cash: `CASH,<amount>,,现金,<account>,<date>,`. Cash counts as $1 a share, so the amount goes in
    `shares`. Several CASH rows (one per account) are summed.
  - `updated` = when the owner last changed the row. Splits after that date are applied to shares and average cost.
    Earlier splits are already in the broker's numbers.
  - Dates are accepted as `YYYY-MM-DD` or `M/D/YYYY`, because Excel rewrites dates on save.
  - Gone: action, fees, strategy, amount. Deposits and withdrawals are not recorded.
- **Sector**: Chinese industry labels kept by Claude in the `sector` column. The first assignment is 核能 (CCJ, OKLO,
  UUUU), 金融科技 (CRCL, HOOD), 航天 (RKLB), 量子计算 (QBTS), 通信设备 (NOK), 云计算与软件 (ORCL), 游戏 (NTDOY).
  An empty sector shows as `未分类`. The allocation chart groups 按股票 or 按行业. Cash is its own slice.
- **Account history**: a holdings snapshot can't rebuild the past. Each price update stores the day's account value
  (total, cash, invested) in a new `account_snapshots` table, so a real history builds up from now on. The account vs
  benchmarks chart shows once there are at least 2 snapshots. Before that, a caption explains why there is no chart.
  The latest day's snapshot is rewritten on each update (it corrects bars saved mid-session). Earlier days are never
  rewritten.
- **Day change** assumes the current holdings were also held at the previous close: Σ shares × (close − previous
  close). There is no deposit adjustment, since deposits are not recorded.
- **Removed from the UI**: the 交易记录 page, 每日复盘's "trades since previous close", realized P&L and strategy columns,
  and the trades table and trade markers on 个股 › 概况. `Service.universe()` loses the "traded but closed" group.
- **Kept**: the trade-ledger code (`importers/manual_csv.py`, `ledger/positions.py`, `analysis/snapshot.py` trade
  functions) and its tests stay, unused by the app, so recording trades can come back. The owner's old file is renamed
  `data/trades.csv.bak`.
- Nothing about valuation, events, facts or the overview columns changes beyond the above.

## Approaches considered

1. **Read the snapshot directly (chosen).** A small `ledger/holdings.py` reads the file and builds the positions frame
   and the account value. Simple, and the meaning is exact.
2. Turn the snapshot into synthetic trades and reuse the ledger. Rejected: the synthetic dates break either the day
   change (if dated today) or the split adjustment (if dated in the past), and the code would claim trades that never
   happened.

## Missing data

Unchanged rules apply. A held ticker with no price makes totals NaN with a note, never 0. A file problem raises
`LedgerError` with the row number. The UI shows it as `holdings.csv 有问题：…`. The details may stay English.

## Left to the builder

The exact module split; how the snapshot table is keyed (one row per date); test fixture shapes.
