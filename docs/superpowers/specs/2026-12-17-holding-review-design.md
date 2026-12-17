# Holding review (持仓复核) — design

Status: draft for the owner's approval.

## Intent

ai-berkshire ends each stock's research with a buy/hold/sell suggestion. It gets there by having an AI play four
investors (段永平, 巴菲特, 芒格, 李录) and averaging their star scores, with no stated formula. That verdict can change
from one run to the next, so we did not borrow it on 2026-12-16. The owner now wants the idea in a form that fits
this project: the masters' principles become **fixed rules over data the app already has**. The rules run over every
stock the owner cares about, and each stock gets one of three verdicts with its reasons.

The owner is not a finance expert. The review should answer "what should I do with each stock?" in plain Chinese,
and it should show where adding money makes most sense. The owner said they may concentrate their holdings further.

## Goals

- One verdict per stock that has a valuation file (all 13 today: 10 held, 3 watched):
  - held: **可以加仓 / 继续持有 / 考虑减仓**;
  - watched (not held): **可以买入 / 继续观察 / 暂不买入**, the same three verdicts in that order.
- Every verdict comes with its reasons in plain Chinese, and the deciding reason comes first.
- **总览:** a new column **建议**, e.g. `可以加仓`.
- **个股 › 概况:** one line `**建议：** 可以加仓 — <deciding reason>`, plus the other reasons as a short list.
- Two new 质量体检 measures that borrow the masters' "good business" test: 净资产收益率 and 有息负债/利润. They are
  reasons only and never decide a verdict.

## Non-goals

- **Position size.** The owner's decision: the verdict looks at the stock alone. A 34% RKLB position is not a reason
  to trim. Concentration is a matter of style, and it belongs to the later risk view.
- No AI role play, no star scores, no weights.
- No trading, and no change to valuation files, red lines, reports or the briefing.
- Options are not counted.
- Stocks without a valuation file get no verdict (`—（没有估值文件）`). Today there are none.
- The checklist's "3 years of negative free cash flow" veto is left out. The app stores only the latest 12 months,
  and the 自由现金流率 measure already shows today's figure.

## Anti-goals

- **A review that always says the same thing.** The strict margin-of-safety rule (add below 0.7× the weighted value)
  gave 继续持有 for all 13 stocks on 2026-12-17. That is why the owner chose the price-band rule.
- **A wall of 考虑减仓 for growth stocks.** Quality and loss-making never decide the verdict on their own.
- **A verdict without its reason.** The owner must always see which rule fired.

## Approaches (chosen by the owner: A)

- **A. Fixed rules in code** (chosen). Same data → same verdict. It is tested like the rest of the app and needs no
  input from the owner. Trade-off: changing a rule means asking Claude.
- B. The same rules with thresholds in an owner-editable file. Dropped: it adds a settings file, and the owner wants no
  new settings or inputs.
- C. Claude writes a verdict per stock at each update, reasoning in the masters' styles. Dropped: this is the role play
  we skipped. It varies from run to run and goes stale between updates.

The judgment parts stay where they already live. 李录's "era trend" is the owner's `buy_reason`. 芒格's inversion is the
red lines (automatic and written) together with the bear case. The review reads them as inputs and never produces new
judgment.

## The rules (owner's decision: rule 2, the stock's own price bands)

Rules 1, 2 and 4 are applied in order, and the first one that fires decides the verdict. Rule 3 only limits rule 4.

1. **A red line is crossed** (any overheat or thesis-broken line in state `hit`) → **考虑减仓** / 暂不买入.
   Deciding reason: `红线越过：<line text>` followed by the check's own sentence.
2. **The valuation can't be read** → no verdict, shown as `—`, with the reason. This covers four cases:
   - a bad file (`估值文件有误`);
   - no price at all;
   - no band (`ValuationResult.band` is None);
   - an engine `error` check (`估值输入有误：<check message>`), because a band built on inputs the engine calls invalid
     must not decide anything.

   *(Claude's call, after the builder check.)*
3. **Red lines can't be fully checked** → the band verdict is capped at **继续持有** / 继续观察: an `可以加仓` becomes
   `继续持有`, and a `考虑减仓` stays. This happens when the red-line file fails to load (`红线文件有误`), when the stock
   has no red-line file (`没有红线文件`), or when any line is in state `unknown` (`无法检查红线：<line text>`). The
   project rule is that missing data is never "ok", so an unchecked line can't vouch for adding money. *(Claude's
   call, after the builder check.)*
4. **Price band** (`ValuationResult.band`, the labels every file uses):

| Band text | Verdict |
|---|---|
| `明显悲观`, `基准区间`, `低于「…」` (default bands: `悲观定价`, `合理区间`) | 可以加仓 / 可以买入 |
| `需验证区间` | 继续持有 / 继续观察 |
| `牛市定价`, `全面成功`, `高于「…」` (default bands: `充分乐观定价`) | 考虑减仓 / 暂不买入 |
| `介于「A」与「B」之间` | A's and B's verdict if they agree; 继续持有 / 继续观察 if not |

The default names are the ones `engine.default_bands` gives a file without `bands:`. They have the same meaning, so they
map the same way *(Claude's call)*. Any other label gives 继续持有 with the reason `价格带名称无法识别：<label>`. Today all 13 files use
the five names.

Deciding reason for a band verdict, for example:
`现价 $18.60 在「基准区间」，相当于加权价值的 1.02 倍：只需要基准情景兑现。`
Plain endings per verdict:
- 可以加仓: `只需要基准情景兑现`;
- 继续持有: `需要事情往好的方向发展`;
- 考虑减仓: `已经按牛市情景定价`.

When the price is taken from the file because no close is stored, add `（价格来自估值文件）`.

**Other reasons** (shown after the deciding one; none of them changes the verdict):
- each red line in state `near`: `接近红线：<line text>`;
- each written red line with `review_due`: `待复核：<line text>`;
- the 质量体检 summary when available, e.g. `质量体检 🟡 3/8`, or `没有 SEC 财报数据` for foreign companies;
- the stock's 异动 short label for the latest market day when it is not `—`;
- the `buy_reason` from the red-line file, when written: `买入理由：<text>`.

Today's preview (2026-12-17 prices, before the new quality measures):
- 可以加仓: CCJ, NOK, OKLO, ORCL;
- 可以买入: DOCN;
- 继续持有: RKLB, CRCL, HOOD, NTDOY, QBTS, UUUU;
- 继续观察: TEM;
- 暂不买入: BE (牛市定价).

## Two new quality measures

They are added to `analysis/quality.py` as measures 7 and 8. The 质量体检 tab and the 总览 质量 column pick them up,
so the column goes from `x/6` to `x/8`.

| # | 指标 | Formula | 🟢 | 🟡 | 🔴 | ⚪ |
|---|---|---|---|---|---|---|
| 7 | 净资产收益率 | net income (12 months) ÷ stockholders' equity (latest) | ≥ 15% | 5–15% | < 5% | net income ≤ 0, or equity ≤ 0 or missing |
| 8 | 有息负债/利润 | debt ÷ net income (12 months), in years | ≤ 3 | 3–5 | > 5 | net income ≤ 0 |

- A loss comes first: net income ≤ 0 → ⚪, as `_interest_cover` does *(Claude's call)*. With a profit and no debt →
  🟢, with the sentence `没有有息负债`.
- Debt that is missing while other balance-sheet items exist is treated as no debt only if the existing `debt` fact
  logic already does so. Otherwise it is ⚪ 没有数据, never 0.
- ROE uses one period, not the checklist's 5-year average, because the app stores the latest value only. The label
  says so: `净资产收益率（近 12 个月）`.
- New SEC item: `stockholders_equity` from `StockholdersEquity`, with fallback
  `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest`.
- Raise `facts.FACTS_VERSION` to 2 so every store refetches once.
- Periods must match the way the existing measures require (`_same_period`). A mismatch gives ⚪.

Standards come from the checklist (ROE > 15% excellent; debt under 3 years of profit).

## Where it lives

- `vibetrader/analysis/review.py`, pure functions:
  - `verdict(band: str | None, lines: list[LineResult], held: bool) -> Verdict`;
  - `Verdict(kind: "add" | "hold" | "trim" | None, label: str, reasons: list[str])`, where `label` is the Chinese
    word for the held/watched case.
- `Service.review(ticker) -> Verdict` puts the valuation, red lines, quality, the move label and holdings together.
  `Service.overview()` adds a `review` column to the holdings and watch rows. It reuses what the overview already
  computes and does not build holdings twice.
- `ui/common.OVERVIEW_LABELS["review"] = "建议"`. 概况 shows the line and reasons. Escape `$` in Markdown.
- CLAUDE.md gets one bullet.

## Constraints

- All user text is Chinese. Plain words, no new settings, missing data never 0.
- Tests never hit the network. UI tests use AppTest.
- Layering: `ui/` imports only `vibetrader.services`, `charts`, `models` and `ui.common`.

## Left to the builder

- Exact wording of sentences beyond the examples above, if they follow the same plain style.
- The order of the other reasons, as long as the deciding reason is first.
- Where in 概况 the line sits, near the red-line line.
