# Estimate cuts: count and size (short design)

Date: 2026-12-18. Status: approved by the owner ("yes both", 2026-12-18).

## Why

The `estimate_cuts` red line (step 7 batch 1) turned 🔴 for HOOD and CCJ on its first day. It counts revisions only:
HOOD had 4 cuts and 1 raise, but next year's average EPS estimate moved −0.9% in 30 days ($2.93 → $2.90) and is
still above where it was 90 days ago. A thesis-broken line ("the business is getting worse") should need the
consensus itself to move, not just several small trims.

## Rule

- `estimate_cuts` gets an optional field `min_drop` (default 0.03).
- **hit:** cuts ≥ 3 and cuts ≥ `ratio` × raises, **and** next fiscal year's average estimate fell at least
  `min_drop` over 30 days.
- **near:** cuts outnumber raises, but the hit rule isn't fully met (including when the average estimate is missing:
  without the size a hit can't be shown).
- **ok / unknown:** unchanged (fewer than 3 analysts or no revision counts → unknown).
- Drop = (estimate 30 days ago − estimate now) / |estimate 30 days ago|, so loss-makers work too. An estimate 30
  days ago smaller than 0.01 in size counts as missing.
- The message adds the two averages and the change, e.g. "平均预测 2.93 → 2.90（−0.9%）", in the stock's own currency
  (no $ sign: CCJ reports in Canadian dollars).

## Data

- `Sentiment` gets `eps_now` and `eps_30d` (Yahoo `eps_trend`, row `+1y`, columns `current` and `30daysAgo`),
  default None.
- The `sentiment` table gets the two columns; an existing database is altered in place (old rows read None).

## Approaches considered

- **Count + size (chosen):** keeps the count as an early hint (near), needs a real move for 🔴.
- **Size only:** simpler, but loses the signal that many analysts lean the same way.
- **Higher ratio (e.g. 5×):** rejected: tuning the number to today's result.

## Effect today

HOOD (−0.9%) and CCJ (−2.2%) move from 🔴 to 🟡; their 建议 follows the price band again, with the near line in the
reasons. CCJ's larger cuts (−10% over 90 days) came after its Q3 mill outage, outside the 30-day window.
