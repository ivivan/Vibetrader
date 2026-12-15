# Vibetrader: a small, honest valuation tool for the stocks I follow

*Draft for the blog. Every chart and number below comes from the tool itself, using Rocket Lab (RKLB) as the example.*

> **Not investment advice.** This is a personal learning project. The numbers are my own assumptions and will be wrong in ways I can't yet see.

## Why I built it

I'm not a finance professional. For a long time my "valuation" of a stock was a feeling: the story sounds great, the chart goes up. Vibetrader is my attempt to replace that feeling with something I can write down, check and revise.

It started as an end-of-day review of my own trades and grew a valuation engine. Today it holds valuations for eight US-listed companies I follow, including Rocket Lab, Bloom Energy, Robinhood, Tempus AI, Cameco and DigitalOcean. Each valuation is a plain text file that records what I believe and why, and every change I make to it is logged.

Three ideas run through it:

1. **Ranges, not a target price.** Every valuation has a bear, a base and a bull case, each with its own probability.
2. **Python does the arithmetic.** The narrative is mine; the arithmetic always runs in code, so a number in a report can always be traced to an input.
3. **Every change needs a reason.** New information becomes a written proposal ("this filing changes these inputs, for this reason"). Only after I approve it does the valuation change.

## What goes in: the data

All of the data is free and end-of-day. There are no paid feeds and no intraday prices.

| Source | What it gives us | How it's used |
|---|---|---|
| **Yahoo Finance** (daily prices) | Close prices, splits, earnings dates | Where today's price sits against the valuation; the price history behind the charts |
| **SEC EDGAR filings** | 10-K, 10-Q, 8-K and the press releases attached to them | Read in full when something material happens: a delay, an acquisition, a financing |
| **SEC XBRL "company facts"** | Reported revenue, cash, debt, share count, operating cash flow, capital spending, stock-based pay | A reality check on the inputs: what growth they need, and how far the share count has moved |
| **Market series** | 10-year Treasury yield, 3-month bill yield, VIX | Context only. The one direct use is the discount rate inside the cash-flow check below |
| **Research and news** | Company guidance, analyst views, industry news | Evidence for the assumptions. Outside reports are used to find weak spots in my method, not as numbers to copy |

The tool sends only ticker symbols to these services; my holdings and trades never leave my machine.

## How a valuation works

### 1. Three futures, priced with simple multiples

For each scenario I choose a target year (2028 for RKLB), a revenue figure and a multiple, the "price per dollar of sales" the market might pay for that kind of business then. Enterprise value minus net debt, divided by diluted shares, gives a value per share, which is then discounted back to today.

The engine supports a few model types: EV/Sales, EV/EBITDA, a model for businesses that earn interest on a balance (such as a stablecoin issuer), and risk-adjusted revenue for pipelines. When a company has two very different businesses, each part gets its own multiple, a "sum of the parts".

**For RKLB the parts matter.** Rocket Lab's core launch-and-space-systems business is valued at 4× / 8× / 14× sales across the three cases. The Iridium business it is buying is a slower-growing telecom operator, so it gets 5× / 6.5× / 8×. Pricing everything at a "space company" multiple would flatter the result.

### 2. Probabilities from events, not gut feeling

Instead of typing "40% / 40% / 20%", I name the events that separate the cases and give each one a probability:

- *Does Neutron (the new rocket) fly before the end of 2027?* 60%
- *If it does, does it fly at least 3 times in 2028?* 30%

The bear case is "the first event fails" (40%). The bull case is "both succeed" (60% × 30% = 18%). The base case is everything in between (42%). This is easier to argue about than a bare percentage, and it's obvious which number to change when news arrives.

### 3. A cash-flow sanity check

A multiple is a shortcut, and shortcuts can hide nonsense. So for every scenario the tool asks a reverse question: *for this value to be fair, what free-cash-flow margin would the company have to keep for good?* Growth fades to 3% over ten years, and cash is discounted at the 10-year Treasury yield plus 7 points. Anything above 25% triggers a warning, because few companies sustain more.

The check never changes a value. It flags assumptions that need a second look.

### 4. Price bands and a written trail

Each valuation file also holds price bands that translate a share price into plain words: *clearly pessimistic*, *base range*, *needs proof*, *bull pricing*, *full success*. When an earnings report or filing lands, the tool builds a briefing of what changed since the last update. I write a proposal, approve or reject it, and the changelog keeps the history.

## RKLB: a few results

### Where the price sits

![RKLB daily close in 2026 against the price bands](images/rklb-price-bands.svg)

RKLB rose to about $150 in early summer 2026 and has since fallen back. At the last close in the tool ($55.84 on December 11) it sits in the **"needs proof" band**: the market is pricing in more than my base case, but not full success.

### Three scenarios against today's price

![Bear, base and bull values per share with probabilities](images/rklb-scenarios.svg)

| | Bear | Base | Bull |
|---|---|---|---|
| Value per share | $9.40 | $25.94 | $66.86 |
| Probability | 40% | 42% | 18% |

The probability-weighted value is **$26.69**. Today's price sits much closer to the bull case than to the base case. In plain words: buying at $55.84 is a bet that Neutron flies on time *and* ramps up quickly.

### How my view changed over three months

![Base-case value at each update, against the share price](images/rklb-history.svg)

This is the chart I find most useful, because it shows the process working. Each point is an approved update:

- **Sep 23:** the first valuation, with a base case of $46.
- **Dec 11:** Neutron's first flight slipped to 2027, and the Iridium deal is being funded by issuing new shares. The base case fell to $39.
- **Dec 12:** a method fix. After comparing with an outside analyst report, I valued Iridium on its own and discounted the 2028 value back to today. The base case fell to $30.
- **Dec 14:** probabilities now come from the event tree, and the multiples were lined up with the cash-flow check. The base case fell to $26.

The price (shown at the last close before each update; the last three updates share the Dec 11 close) stayed well above the value the whole time. That gap is the "needs proof" premium.

### What the cash-flow check says

![Free-cash-flow margin each scenario requires, against today's](images/rklb-cash-check.svg)

Over the last 12 months (to September 30, 2026), Rocket Lab's free-cash-flow margin was **−46%**: it spends heavily on Neutron. Even my bear case needs a lasting margin of 32%, and the bull case needs 42%. That's above the 25% warning line in every scenario.

One counter-intuitive detail: the bear case needs a *higher* margin than the base case. The bear case assumes slower growth, so the business has fewer years of expansion to grow into its value and must squeeze more cash out of each dollar of sales.

The check doesn't say the valuation is wrong. It says that every RKLB scenario, even the gloomy one, quietly assumes Rocket Lab ends up far more profitable than nearly any company today. That's worth knowing before buying at the bull end.

## What I've learned so far

- **Writing assumptions down changes them.** Every RKLB update since the first one *lowered* the value, mostly because writing the method down exposed where I'd been generous.
- **Ranges beat a single number.** "$9 to $67, weighted around $27" is more honest than any one target price.
- **Checks matter more than models.** The most useful parts are the boring ones: the cash-flow check, the share-count check, the changelog.

*Built with Python, pandas and Streamlit, with help from Claude Code. All data is free and end-of-day. Again: not investment advice.*
