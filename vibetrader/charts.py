"""Plotly figure builders. Plotly (not Streamlit) so the same figures work in a future FastAPI/HTML UI.

Colors: the dataviz skill's validated reference palette, categorical slots in fixed order.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BUY_COLOR, SELL_COLOR = "#008a17", "#ec4647"
INK, INK_2, GRID = "#191919", "#666666", "#ececec"
GRID_STRONG, NEUTRAL = "#b5b5b5", "#c9c9c9"
UP, DOWN = BUY_COLOR, SELL_COLOR


def _layout(fig: go.Figure, *, yformat: str | None = None, legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        margin={"l": 8, "r": 8, "t": 8, "b": 8},
        height=380,
        font={"color": INK_2},
        hovermode="x unified",
        showlegend=legend,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickformat=yformat)
    return fig


def account_chart(history: pd.DataFrame, benchmarks: pd.DataFrame) -> go.Figure:
    """Account total vs benchmark closes, each rebased to 100 at the account's first date."""
    fig = go.Figure()
    h = history.dropna(subset=["total"])
    if h.empty:
        return _layout(fig)
    start = h["date"].iloc[0]
    fig.add_scatter(
        x=h["date"],
        y=h["total"] / h["total"].iloc[0] * 100,
        name="Account",
        line={"color": SERIES[0], "width": 2},
    )
    for i, (tk, g) in enumerate(
        benchmarks[benchmarks["date"] >= start].groupby("ticker", sort=True), start=1
    ):
        g = g.sort_values("date")
        fig.add_scatter(
            x=g["date"],
            y=g["close"] / g["close"].iloc[0] * 100,
            name=tk,
            line={"color": SERIES[i], "width": 2},
        )
    return _layout(fig)


def allocation_chart(alloc: pd.DataFrame) -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=alloc["weight"],
            y=alloc["label"],
            orientation="h",
            marker={"color": SERIES[0]},
            customdata=alloc["market_value"],
            hovertemplate="%{y}: %{x:.1%} ($%{customdata:,.0f})<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed")
    fig = _layout(fig, legend=False)
    fig.update_layout(hovermode="closest", height=max(160, 40 * len(alloc)))
    fig.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=GRID)
    fig.update_yaxes(showgrid=False)
    return fig


def _trade_markers(fig: go.Figure, trades: pd.DataFrame | None, row: int) -> None:
    if trades is None or trades.empty:  # holdings.csv keeps no trades
        return
    for action, name, symbol, color in (
        ("BUY", "Buy", "triangle-up", BUY_COLOR),
        ("SELL", "Sell", "triangle-down", SELL_COLOR),
    ):
        t = trades[trades["action"] == action]
        if t.empty:
            continue
        fig.add_scatter(
            x=t["date"],
            y=t["price"],
            name=name,
            mode="markers",
            marker={"symbol": symbol, "size": 12, "color": color, "line": {"color": "#ffffff", "width": 2}},
            customdata=t[["shares", "strategy"]].to_numpy(),
            hovertemplate=name + " %{customdata[0]} @ $%{y:,.2f} (%{customdata[1]})<extra></extra>",
            row=row,
            col=1,
        )


def candlestick_chart(
    bars: pd.DataFrame,
    trades: pd.DataFrame | None = None,
    *,
    show_ma: bool = True,
    show_bb: bool = False,
    earnings_dates: list | None = None,
) -> go.Figure:
    """Price (candles) / volume / RSI / MACD panels sharing one date axis. `bars` from add_technicals."""
    fig = make_subplots(
        rows=4, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.52, 0.14, 0.14, 0.20]
    )
    x = bars["date"]
    fig.add_candlestick(
        x=x,
        open=bars["open"],
        high=bars["high"],
        low=bars["low"],
        close=bars["close"],
        name="Price",
        increasing={"line": {"color": UP}, "fillcolor": UP},
        decreasing={"line": {"color": DOWN}, "fillcolor": DOWN},
        row=1,
        col=1,
    )
    if show_ma:
        for col, color, label in (("sma50", SERIES[1], "50-day avg"), ("sma200", SERIES[6], "200-day avg")):
            fig.add_scatter(x=x, y=bars[col], name=label, line={"color": color, "width": 1.5}, row=1, col=1)
    if show_bb:
        for col, label in (("bb_upper", "Bollinger upper"), ("bb_lower", "Bollinger lower")):
            fig.add_scatter(
                x=x, y=bars[col], name=label, line={"color": INK_2, "width": 1, "dash": "dot"}, row=1, col=1
            )
    _trade_markers(fig, trades, row=1)

    fig.add_bar(x=x, y=bars["volume"], name="Volume", marker={"color": NEUTRAL}, row=2, col=1)
    fig.add_scatter(
        x=x,
        y=bars["vol_avg20"],
        name="20-day avg volume",
        line={"color": SERIES[1], "width": 1.5},
        row=2,
        col=1,
    )

    fig.add_scatter(
        x=x, y=bars["rsi14"], name="RSI(14)", line={"color": SERIES[0], "width": 1.5}, row=3, col=1
    )
    for level in (30, 70):
        fig.add_hline(y=level, line={"color": GRID_STRONG, "width": 1, "dash": "dash"}, row=3, col=1)

    hist_colors = [UP if v >= 0 else DOWN for v in bars["macd_hist"].fillna(0)]
    fig.add_bar(x=x, y=bars["macd_hist"], name="MACD histogram", marker={"color": hist_colors}, row=4, col=1)
    fig.add_scatter(x=x, y=bars["macd"], name="MACD", line={"color": SERIES[0], "width": 1.5}, row=4, col=1)
    fig.add_scatter(
        x=x, y=bars["macd_signal"], name="Signal", line={"color": SERIES[1], "width": 1.5}, row=4, col=1
    )

    # earnings dates: one dashed line through all panels, labelled "E" at the top
    if len(x):
        for d in earnings_dates or []:
            if x.iloc[0] <= d <= x.iloc[-1]:
                fig.add_shape(
                    type="line",
                    x0=d,
                    x1=d,
                    xref="x",
                    yref="paper",
                    y0=0,
                    y1=1,
                    line={"color": INK_2, "width": 1, "dash": "dash"},
                )
                fig.add_annotation(
                    x=d,
                    xref="x",
                    y=1,
                    yref="paper",
                    text="E",
                    showarrow=False,
                    yanchor="bottom",
                    font={"color": INK_2, "size": 11},
                    hovertext=f"Earnings {d}",
                )

    fig = _layout(fig)
    fig.update_layout(height=760, bargap=0.1, xaxis_rangeslider_visible=False)
    fig.update_xaxes(rangebreaks=[{"bounds": ["sat", "mon"]}])
    fig.update_yaxes(title_text="Price", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)
    fig.update_yaxes(title_text="RSI", range=[0, 100], tickvals=[30, 70], row=3, col=1)
    fig.update_yaxes(title_text="MACD", row=4, col=1)
    return fig


SCENARIO_NAMES = {"bear": "熊市", "base": "基准", "bull": "牛市"}
BAND_FILLS = ("#f4f4f4", "#e6e6e6")


def valuation_bands_chart(result) -> go.Figure:
    """Price bands (shaded) with bear/base/bull values and the current price on one price axis.

    `result` is a vibetrader.valuation.engine.ValuationResult.
    """
    import math

    from vibetrader.valuation.report import band_range

    values = dict(zip(result.scenarios["scenario"], result.scenarios["value"], strict=True))
    edges = [e for b in result.bands for e in (b.low, b.high) if e is not None]
    points = [v for v in values.values() if math.isfinite(v)]
    if result.price is not None:
        points.append(result.price)
    top = max([*edges, *points, 1.0]) * 1.15

    fig = go.Figure()
    bands = sorted(result.bands, key=lambda b: -math.inf if b.low is None else b.low)
    for i, b in enumerate(bands):
        x0, x1 = (0 if b.low is None else b.low), (top if b.high is None else b.high)
        fig.add_shape(
            type="rect",
            xref="x",
            yref="paper",
            x0=x0,
            x1=x1,
            y0=0,
            y1=1,
            line_width=0,
            fillcolor=BAND_FILLS[i % 2],
            layer="below",
        )
        fig.add_annotation(
            x=(x0 + x1) / 2,
            y=1,
            yref="paper",
            yanchor="bottom",
            text=f"{b.label}<br>{band_range(b)}",
            showarrow=False,
            font={"color": INK_2, "size": 11},
        )
    for color, (scenario, value) in zip(SERIES, values.items(), strict=False):
        if not math.isfinite(value):
            continue
        fig.add_trace(
            go.Scatter(
                x=[value],
                y=[0],
                name=SCENARIO_NAMES[scenario],
                mode="markers+text",
                marker={"size": 12, "color": color, "line": {"color": "white", "width": 2}},
                text=[f"{SCENARIO_NAMES[scenario]} ${value:,.0f}"],
                textposition="bottom center",
                textfont={"color": INK},
                hovertemplate=f"{SCENARIO_NAMES[scenario]}: $%{{x:,.2f}}<extra></extra>",
            )
        )
    if result.price is not None:
        fig.add_trace(
            go.Scatter(
                x=[result.price],
                y=[0],
                name="现价",
                mode="markers+text",
                marker={"symbol": "line-ns", "size": 44, "line": {"color": INK, "width": 2}},
                text=[f"现价 ${result.price:,.2f}"],
                textposition="top center",
                textfont={"color": INK},
                hovertemplate="现价: $%{x:,.2f}<extra></extra>",
            )
        )
    _layout(fig, legend=True)
    fig.update_layout(
        height=260,
        hovermode="closest",
        margin={"l": 8, "r": 8, "t": 56, "b": 8},
        legend={"orientation": "h", "yanchor": "top", "y": -0.25, "x": 0},
    )
    fig.update_xaxes(range=[0, top], tickprefix="$", showgrid=True, gridcolor=GRID)
    fig.update_yaxes(visible=False, range=[-1, 1])
    return fig
