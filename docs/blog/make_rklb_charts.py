"""Build the RKLB charts for the blog introduction as plain SVG files (no plotting library needed).

Run from the repo root:  .venv/bin/python docs/blog/make_rklb_charts.py
All numbers come from the valuation engine, the local price store and research/RKLB/changelog.md.
"""

from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path

from vibetrader.config import Settings
from vibetrader.services import Service
from vibetrader.store.sqlite import PriceStore

OUT = Path(__file__).parent / "images"
TICKER = "RKLB"

# reference palette (dataviz skill), light mode; validated: blue/orange/aqua pass, contrast WARN → direct labels
SURFACE, TEXT, TEXT2, GRID = "#ffffff", "#191919", "#666666", "#e7e7e7"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9c9c9c"
BAND_FILLS = ["#f3f3f3", "#e3eefb", "#f3f3f3", "#e3eefb", "#f3f3f3"]  # alternating, recessive
FONT = "font-family='-apple-system, Segoe UI, Helvetica, Arial, sans-serif'"

# valuation history from research/RKLB/changelog.md (values as recorded when each update was approved)
HISTORY = [
    ("Sep 23", date(2026, 9, 23), 46.0, None),
    ("Dec 11", date(2026, 12, 11), 39.0, None),
    ("Dec 12", date(2026, 12, 12), 30.0, 34.0),
    ("Dec 14", date(2026, 12, 14), 26.0, 27.0),
]
EN = {"bear": "Bear", "base": "Base", "bull": "Bull"}
BAND_EN = {"明显悲观": "Clearly pessimistic", "基准区间": "Base range", "需验证区间": "Needs proof",
           "牛市定价": "Bull pricing", "全面成功": "Full success"}


def svg(w: int, h: int, body: list[str], title: str, subtitle: str) -> str:
    head = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{w}' height='{h}' viewBox='0 0 {w} {h}' {FONT}>",
        f"<rect width='{w}' height='{h}' fill='{SURFACE}'/>",
        f"<text x='24' y='32' font-size='18' font-weight='600' fill='{TEXT}'>{escape(title)}</text>",
        f"<text x='24' y='54' font-size='13' fill='{TEXT2}'>{escape(subtitle)}</text>",
    ]
    return "\n".join(head + body + ["</svg>"])


def text(x, y, s, size=12, fill=TEXT2, anchor="start", weight="400") -> str:
    return (f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' fill='{fill}' text-anchor='{anchor}' "
            f"font-weight='{weight}'>{escape(s)}</text>")


def price_chart(prices, bands, price, price_day) -> str:
    w, h, l, r, t, b = 860, 440, 64, 170, 80, 40
    ys = [p for _, p in prices]
    lo, hi = 0.0, max(max(ys), max(bd.low or 0 for bd in bands)) * 1.08
    x0, x1 = prices[0][0], prices[-1][0]
    span = (x1 - x0).days or 1
    X = lambda d: l + (d - x0).days / span * (w - l - r)  # noqa: E731
    Y = lambda v: t + (hi - v) / (hi - lo) * (h - t - b)  # noqa: E731
    body = []
    for i, bd in enumerate(bands):  # price bands as recessive horizontal strips, labelled on the right
        top, bot = min(bd.high if bd.high is not None else hi, hi), bd.low if bd.low is not None else lo
        body.append(f"<rect x='{l}' y='{Y(top):.1f}' width='{w - l - r}' height='{Y(bot) - Y(top):.1f}' "
                    f"fill='{BAND_FILLS[i % 5]}'/>")
        body.append(text(w - r + 8, (Y(top) + Y(bot)) / 2 + 4, BAND_EN.get(bd.label, bd.label), 11))
    for v in range(0, int(hi) + 1, 20):  # recessive grid
        body.append(f"<line x1='{l}' x2='{w - r}' y1='{Y(v):.1f}' y2='{Y(v):.1f}' stroke='{GRID}' stroke-width='1'/>")
        body.append(text(l - 8, Y(v) + 4, f"${v}", 11, anchor="end"))
    for m in range(1, 13):
        d = date(x0.year, m, 1)
        if x0 <= d <= x1:
            body.append(text(X(d), h - b + 18, d.strftime("%b"), 11, anchor="middle"))
    pts = " ".join(f"{X(d):.1f},{Y(p):.1f}" for d, p in prices)
    body.append(f"<polyline points='{pts}' fill='none' stroke='{BLUE}' stroke-width='2' stroke-linejoin='round'/>")
    body.append(f"<circle cx='{X(price_day):.1f}' cy='{Y(price):.1f}' r='4' fill='{BLUE}' stroke='{SURFACE}' stroke-width='2'/>")
    label = f"${price:.2f} on {price_day:%b %d}"
    body.append(f"<text x='{X(price_day) - 10:.1f}' y='{Y(price) + 28:.1f}' font-size='12' font-weight='600' "
                f"text-anchor='end' fill='{TEXT}' stroke='{SURFACE}' stroke-width='4' paint-order='stroke'>{escape(label)}</text>")
    return svg(w, h, body, "RKLB daily close in 2026, against our price bands",
               "Bands come from the valuation file; the price sits in the 'needs proof' band")


def scenario_chart(rows, price, weighted) -> str:
    w, h, l, r, t = 860, 300, 150, 60, 90
    hi = max(max(v for _, v, _ in rows), price) * 1.45
    X = lambda v: l + v / hi * (w - l - r)  # noqa: E731
    body, bar_h, gap = [], 34, 22
    bottom = t + len(rows) * (bar_h + gap) - gap
    for v, label, color, dash in [(price, f"Price ${price:.2f}", ORANGE, ""), (weighted, f"Weighted ${weighted:.2f}", TEXT2, "5,4")]:
        body.append(f"<line x1='{X(v):.1f}' x2='{X(v):.1f}' y1='{t - 14}' y2='{bottom + 6}' stroke='{color}' "
                    f"stroke-width='2' stroke-dasharray='{dash}'/>")
        body.append(text(X(v), t - 20, label, 12, TEXT, "middle", "600"))
    for i, (name, v, p) in enumerate(rows):
        y = t + i * (bar_h + gap)
        body.append(text(l - 12, y + bar_h / 2 - 2, name, 13, TEXT, "end", "600"))
        body.append(text(l - 12, y + bar_h / 2 + 13, f"probability {p:.0%}", 11, TEXT2, "end"))
        body.append(f"<rect x='{l}' y='{y}' width='{X(v) - l:.1f}' height='{bar_h}' rx='4' fill='{BLUE}'/>")
        body.append(f"<text x='{X(v) + 8:.1f}' y='{y + bar_h / 2 + 5:.1f}' {FONT} font-size='12' fill='{TEXT}' stroke='{SURFACE}' "
                    f"stroke-width='5' paint-order='stroke' font-weight='600'>${v:.2f}</text>")
    return svg(w, h, body, "Three scenarios for RKLB, per share",
               "Probabilities come from two events: Neutron's first flight (60%), then a launch cadence (30%)")


def history_chart(points) -> str:
    w, h, l, r, t, b = 860, 380, 64, 40, 100, 50
    hi = max(max(p for *_, p in points), max(v for _, _, v, _, _ in points)) * 1.15
    n = len(points)
    X = lambda i: l + 40 + i * (w - l - r - 80) / (n - 1)  # noqa: E731
    Y = lambda v: t + (hi - v) / hi * (h - t - b)  # noqa: E731
    body = []
    for v in range(0, int(hi) + 1, 20):
        body.append(f"<line x1='{l}' x2='{w - r}' y1='{Y(v):.1f}' y2='{Y(v):.1f}' stroke='{GRID}'/>")
        body.append(text(l - 8, Y(v) + 4, f"${v}", 11, anchor="end"))
    series = [("Base-case value", BLUE, [v for _, _, v, _, _ in points]),
              ("Share price (last close)", ORANGE, [p for *_, p in points])]
    for name, color, vals in series:
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        body.append(f"<polyline points='{pts}' fill='none' stroke='{color}' stroke-width='2'/>")
        for i, v in enumerate(vals):
            body.append(f"<circle cx='{X(i):.1f}' cy='{Y(v):.1f}' r='4.5' fill='{color}' stroke='{SURFACE}' stroke-width='2'/>")
            dy = -12 if color == ORANGE else 20
            body.append(text(X(i), Y(v) + dy, f"${v:.0f}", 12, TEXT, "middle", "600"))
    for i, (label, *_rest) in enumerate(points):
        body.append(text(X(i), h - b + 22, label, 12, TEXT2, "middle"))
    # legend (two series → legend always present)
    lx = l
    for name, color, _ in series:
        body.append(f"<rect x='{lx}' y='70' width='14' height='4' rx='2' fill='{color}'/>")
        body.append(text(lx + 20, 76, name, 12, TEXT))
        lx += 190
    return svg(w, h, body, "How each RKLB update moved our base case",
               "Delays, new financing and two method improvements pulled the value down while the price stayed high")


def cash_chart(rows, today) -> str:
    w, h, l, r, t, b = 860, 340, 64, 40, 80, 50
    lo, hi = min(today, 0) * 1.15, max(max(v for _, v in rows), 0.25) * 1.25
    Y = lambda v: t + (hi - v) / (hi - lo) * (h - t - b)  # noqa: E731
    bars = [*rows, ("Today", today)]
    bw, gap = 110, 70
    body = []
    for v in (-0.4, -0.2, 0.0, 0.2, 0.4):
        if lo <= v <= hi:
            body.append(f"<line x1='{l}' x2='{w - r}' y1='{Y(v):.1f}' y2='{Y(v):.1f}' stroke='{GRID}'/>")
            body.append(text(l - 8, Y(v) + 4, f"{v:.0%}", 11, anchor="end"))
    for i, (name, v) in enumerate(bars):
        x = l + 60 + i * (bw + gap)
        color = GRAY if name == "Today" else BLUE
        y0, y1 = sorted([Y(0), Y(v)])
        body.append(f"<rect x='{x}' y='{y0:.1f}' width='{bw}' height='{y1 - y0:.1f}' rx='4' fill='{color}'/>")
        body.append(text(x + bw / 2, (Y(v) - 8) if v >= 0 else (Y(v) + 18), f"{v:.0%}", 13, TEXT, "middle", "600"))
        body.append(text(x + bw / 2, h - b + 22, name, 12, TEXT2, "middle"))
    body.append(f"<line x1='{l}' x2='{w - r}' y1='{Y(0.25):.1f}' y2='{Y(0.25):.1f}' stroke='{ORANGE}' stroke-width='2' stroke-dasharray='5,4'/>")
    body.append(text(w - r, Y(0.25) - 24, "25% warning line:", 12, TEXT, "end", "600"))
    body.append(text(w - r, Y(0.25) - 8, "few companies sustain more", 12, TEXT2, "end"))
    return svg(w, h, body, "Cash-flow check: the lasting free-cash-flow margin each value requires",
               "A check only, never mixed into the value. 'Today' is the last 12 months from SEC filings")


def main() -> None:
    settings = Settings.from_env()
    view = Service(settings).valuation(TICKER)
    res = view.result
    OUT.mkdir(parents=True, exist_ok=True)
    store = PriceStore(settings.db_path)
    df = store.get_prices([TICKER], start=date(2026, 1, 1))
    prices = list(zip(df["date"], df["close"]))
    (OUT / "rklb-price-bands.svg").write_text(price_chart(prices, res.bands, res.price, res.price_date), encoding="utf-8")
    rows = [(EN[s], res.value(s), float(res.scenarios.set_index("scenario").loc[s, "probability"]))
            for s in ("bear", "base", "bull")]
    (OUT / "rklb-scenarios.svg").write_text(scenario_chart(rows, res.price, res.weighted), encoding="utf-8")
    on = {d: c for d, c in prices}
    pts = []
    for label, d, base, weighted in HISTORY:
        day = max(k for k in on if k <= d)
        pts.append((label, d, base, weighted, on[day]))
    (OUT / "rklb-history.svg").write_text(history_chart(pts), encoding="utf-8")
    cash = [(EN[s], res.cash[s].margin) for s in ("bear", "base", "bull") if s in res.cash]
    (OUT / "rklb-cash-check.svg").write_text(cash_chart(cash, res.fcf_now[0]), encoding="utf-8")
    print(f"price {res.price} on {res.price_date}; values", {s: round(res.value(s), 2) for s in ("bear", "base", "bull")},
          "weighted", round(res.weighted, 2), "cash", {k: round(v.margin, 3) for k, v in res.cash.items()},
          "fcf now", res.fcf_now, "history prices", [(p[0], round(p[4], 2)) for p in pts])


if __name__ == "__main__":
    main()
