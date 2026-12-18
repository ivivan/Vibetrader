from datetime import timedelta

import streamlit as st

from ui.common import (
    EARNINGS_CONFIG,
    FILING_CONFIG,
    fmt,
    get_service,
    guard,
    money,
    pct,
    require_data,
)
from vibetrader import charts
from vibetrader.services import QUALITY_ICONS, RED_LINE_ICONS, lead_type

SCENARIO = {"bear": "熊市", "base": "基准", "bull": "牛市"}
NO_FILE = "还没有估值文件。需要时让 Claude 用 scenario-valuation 技能建立。"

svc = get_service()
st.title("个股")
require_data(svc)

universe = guard(svc.universe)
if not universe:
    st.info("还没有股票：在 holdings.csv 或 watchlist.csv 里添加，或建立估值文件。")
    st.stop()

asked = (st.query_params.get("t") or "").upper()
if asked and asked not in universe:
    st.info(f"没有找到 {asked}，先显示 {universe[0]}。")
holdings = guard(svc.holdings)
held = set(holdings["ticker"]) if not holdings.empty else set()
# The selector keeps its own state (a fixed key). The URL's ticker is applied only when it is new (a link from
# 总览, a bookmark), so a pick in the selector is never overridden by the previous URL.
if asked in universe and st.session_state.get("stock_applied") != asked:
    st.session_state["stock_ticker"] = asked
if st.session_state.get("stock_ticker") not in universe:
    st.session_state["stock_ticker"] = universe[0]
ticker = st.selectbox(
    "股票", universe, key="stock_ticker", format_func=lambda t: f"{t}（持有）" if t in held else t
)
st.query_params["t"] = ticker
st.session_state["stock_applied"] = ticker

# the valuation is computed once and shared by the 估值, 检验 and 消息与财报 tabs
view, error, changes = None, None, None
if ticker in svc.valuation_tickers():
    try:
        view = svc.valuation(ticker)
        changes = svc.changes(ticker)
    except ValueError as e:  # ValuationError: the message names the file and the field
        error = str(e)


def no_valuation() -> bool:
    """Say why there is nothing to show; True when the tab should stop."""
    if error is not None:
        st.error(f"估值文件有误：{error}")
        return True
    if view is None:
        st.info(NO_FILE)
        return True
    return False


def summary_tab(t: str) -> None:
    row = holdings[holdings["ticker"] == t] if t in held else None
    m = st.columns(6)
    if row is None:
        m[0].metric("持股", "未持有")
    else:
        p = row.iloc[0]
        m[0].metric("持股", fmt(p["shares"], "{:,.2f}"))
        m[1].metric("平均成本", money(p["avg_cost"]))
        m[2].metric("市值", money(p["market_value"]))
        m[3].metric("仓位", fmt(p["weight"], "{:.1%}"))
        m[4].metric("浮动盈亏", money(p["unrealized_pnl"]), pct(p["unrealized_pct"]))
        m[5].metric("行业", p["sector"] or "未分类")
    lines = guard(lambda: svc.redline_summary(t))
    if lines:
        st.markdown(f"**红线：** {lines}，详见「论文与红线」。")
    review = guard(lambda: svc.review(t))
    if review:
        st.markdown(f"**建议：** {review.label} — {review.reasons[0]}".replace("$", "\\$"))
        if len(review.reasons) > 1:
            st.markdown("\n".join(f"- {r}" for r in review.reasons[1:]).replace("$", "\\$"))
    last = svc.latest_day()
    move = guard(lambda: svc.move_detail(t, last)) if last else None
    if move:
        st.markdown("**最近一个交易日：** " + move.replace("$", "\\$"))

    bars = guard(lambda: svc.position_detail(t))
    if bars.empty:
        st.info(f"还没有 {t} 的价格数据：在「数据状态」页点击「更新价格」。")
        return
    last = bars.iloc[-1]
    vol_ratio = last["volume"] / last["vol_avg20"] if last["vol_avg20"] else float("nan")
    k = st.columns(5)
    k[0].metric("收盘价", fmt(last["close"], "${:,.2f}"), str(last["date"]), delta_color="off")
    k[1].metric("RSI(14)", fmt(last["rsi14"], "{:.0f}"))
    k[2].metric("ATR(14) 占价格", fmt(last["atr14"] / last["close"], "{:.1%}"))
    k[3].metric("成交量 / 20 日均量", fmt(vol_ratio, "{:.2f}x"))
    k[4].metric("MACD 相对信号线", fmt(last["macd_hist"], "{}", lambda v: "上方" if v > 0 else "下方"))

    order_levels_section(t)

    with st.expander("K 线与指标", expanded=False):
        c = st.columns([3, 1, 1])
        span = c[0].radio("区间", ["3个月", "6个月", "1年", "全部"], index=2, horizontal=True)
        show_ma = c[1].toggle("50/200 日均线", value=True)
        show_bb = c[2].toggle("布林带", value=False)
        # indicators are computed on full history first, then the view is narrowed
        days = {"3个月": 92, "6个月": 183, "1年": 365}.get(span)
        view_bars = bars
        if days:
            start = bars["date"].iloc[-1] - timedelta(days=days)
            view_bars = bars[bars["date"] >= start]
        earnings = svc.earnings_history(t)
        st.plotly_chart(
            charts.candlestick_chart(
                view_bars, show_ma=show_ma, show_bb=show_bb, earnings_dates=list(earnings["date"])
            ),
            width="stretch",
        )


def order_levels_section(t: str) -> None:
    st.markdown("#### 挂单参考")
    side_zh = st.radio("方向", ["买入", "卖出"], horizontal=True, key="order_side")
    v = guard(lambda: svc.order_levels(t, "buy" if side_zh == "买入" else "sell"))
    if v.reason:
        st.info(v.reason)
        return
    if v.earnings_note:
        st.warning(v.earnings_note)
    if not v.levels:
        st.info("现价" + ("下方" if v.side == "buy" else "上方") + "没有可参考的价位。")
    else:
        rate = lambda x: "—" if x is None else f"{x:.0%}"
        st.dataframe(
            [
                {
                    "价位": f"${lv.price:,.2f}",
                    "来源": "、".join(lv.sources),
                    "离现价": f"{lv.distance:+.1%}",
                    "1 天内成交率": rate(lv.fill_1d),
                    "5 天内成交率": rate(lv.fill_5d),
                }
                for lv in v.levels
            ],
            hide_index=True,
            width="stretch",
        )
    st.caption(
        f"以 {v.date} 收盘价 ${v.close:,.2f} 为准。这些是参考价位，不是建议价；成交率是过去一年的统计，不保证将来。"
        "1 天内成交率：过去一年里，按当天收盘价挂同样距离的单子，第二个交易日就能成交的天数占比；"
        "5 天内成交率：接下来 5 个交易日内成交的占比。离现价越远越便宜（卖出时越贵），但成交机会越小。"
    )


def valuation_tab(t: str) -> None:
    if no_valuation():
        return
    vf, r = view.file, view.result
    st.subheader(f"{vf.ticker} 估值 · 参数版本 {vf.as_of}")
    price_text = "—" if r.price is None else f"${r.price:,.2f}"
    price_source = "参数文件价格" if r.price_from_file else "收盘"
    basis = f"价格 {price_text}（{r.price_date or vf.as_of} {price_source}）· 模型 {view.model_label}" + (
        f" · 目标年度 {vf.target_year}" if vf.target_year else ""
    )
    if view.history is not None:
        latest = view.history.iloc[0]
        previous = f"（上一版 {view.history.iloc[1, 0]}）" if len(view.history) > 1 else ""
        st.info(f"**本版 {latest.iloc[0]}**：{latest.iloc[1]}{previous}\n\n{basis}")
    else:
        st.info(f"**参数日期 {vf.as_of}**（changelog.md 还没有记录）\n\n{basis}")

    for c in r.checks:
        {"error": st.error, "warning": st.warning, "info": st.info}[c.level](c.message)

    m = st.columns(4)
    m[0].metric("价格", price_text)
    if r.price is not None:
        m[0].caption(f"{price_source} {r.price_date or vf.as_of}")
    m[1].metric("价格区间", r.band or "—")
    m[2].metric("最接近情景", SCENARIO.get(r.closest, "—"))
    m[3].metric("概率加权估值", f"${r.weighted:,.2f}" if r.weighted is not None else "—")
    st.plotly_chart(charts.valuation_bands_chart(r), width="stretch")
    st.markdown("**价格带**")
    st.caption(
        (
            "价格带是你在参数文件里手动设定的区间"
            if view.bands_from_file
            else "参数文件没有设定价格带：按熊/基/牛价值自动划分"
        )
        + "，用来判断现价处于什么定价状态；熊市、基准、牛市是模型算出的每股价值。两者相互独立，"
        "价格带之间的空档不属于任何一档。"
    )
    st.dataframe(view.bands, hide_index=True)

    st.subheader("情景")
    st.dataframe(view.table, hide_index=True)
    for s, text in vf.narratives.items():
        st.markdown(f"**{SCENARIO.get(s, s)}**：{text}")
    if view.tree:
        st.markdown("**概率来自两个事件**")
        st.markdown("\n".join(f"- {line}" for line in view.tree))

    if view.implied:
        st.subheader(f"现价 {price_text}（{r.price_date or vf.as_of} {price_source}）意味着什么")
        st.markdown("其他基准参数不变时，要让基准情景值这个价，需要：")
        st.markdown("\n".join(f"- {line}" for line in view.implied))

    if view.sensitivity is not None:
        st.subheader("敏感性（基准情景，每股价值）")
        st.dataframe(view.sensitivity, hide_index=True)

    st.markdown("观察项与证伪条件已移到「论文与红线」。")

    st.subheader("变更记录（最新在前）")
    if view.history is not None:
        st.dataframe(view.history, hide_index=True)
    else:
        st.markdown(view.changelog or "还没有 changelog.md。")

    if st.button("写报告", help="把 Markdown 报告保存到 research/<代码>/reports/"):
        st.success(f"已保存：{svc.write_report(t)}")


def checks_tab() -> None:
    if no_valuation():
        return
    st.subheader("现实检验")
    st.caption("每个情景的假设与公司最新财报数字的对比。")
    if view.reality:
        st.markdown("\n".join(f"- {line}" for line in view.reality))
    else:
        st.caption(view.facts_note or "没有可对比的财报数字。")

    st.subheader("现金流检验")
    st.caption("只作对照，不改变估值：每个情景要值这个价，公司需要长期保持多高的自由现金流率。")
    st.markdown("\n".join(f"- {line}" for line in view.cash) or "—")

    st.subheader("翻转测试")
    st.caption("只作对照：倍数和折现率小幅变动时，结论是否还成立。")
    st.markdown(view.flip.replace("$", "\\$") if view.flip else "—")  # "$a–$b" is not a formula

    if changes is not None and changes.comparison is not None:
        st.subheader("估值参数与最新财报对照")
        st.caption("参数文件里的股数和净债务，与公司最新财报的数字并排。")
        st.dataframe(changes.comparison, hide_index=True)


def news_tab(t: str) -> None:
    if changes is not None:
        st.subheader("自估值以来的变化")
        st.caption(f"从参数日期 {changes.since} 到最新收盘。")
        st.dataframe(changes.market, hide_index=True)
        if changes.relative:
            st.markdown("\n".join(f"- {line}" for line in changes.relative))

    st.subheader("最近的异动")
    moves = guard(lambda: svc.recent_moves(t))
    if moves.empty:
        st.caption("最近 30 个交易日没有异动。")
    else:
        st.caption("大涨大跌的日子：大盘还是个股原因，以及当天的公司公告（收盘后数据，不含新闻）。")
        bullets = [f"- **{r.date}** {r.move}" for r in moves.itertuples()]
        st.markdown("\n".join(bullets).replace("$", "\\$"))

    st.subheader("财报")
    earnings = svc.earnings_history(t)
    if earnings.empty:
        st.caption("没有财报日期（基金没有；或者还没更新）。")
    else:
        st.dataframe(earnings, hide_index=True, column_config=EARNINGS_CONFIG)

    st.subheader("SEC 申报文件（近一年）")
    filings = svc.filings([t])
    if filings.empty:
        st.caption("没有保存的申报文件（不是 SEC 申报公司、没有设置 SEC 联系人，或者还没更新）。")
    else:
        st.dataframe(filings.drop(columns=["ticker"]), hide_index=True, column_config=FILING_CONFIG)

    st.subheader("最新财报数据（SEC）")
    table, note = svc.facts(t)
    if table is None:
        st.caption(note)
    else:
        st.caption("来自公司向 SEC 提交的财报（XBRL），仅供对照，不会修改估值文件。")
        st.dataframe(
            table,
            hide_index=True,
            column_config={"链接": st.column_config.LinkColumn("链接", display_text="filing")},
        )


def redlines_tab(t: str) -> None:
    v = guard(lambda: svc.redlines(t))
    if v is None:
        st.info("还没有红线：让 Claude 用 scenario-valuation 技能起草一份。")
        return
    if v.error:
        st.error(f"红线文件有误：{v.error}")
        return
    if v.buy_reason:
        st.markdown(f"**买入理由：** {v.buy_reason}")
    st.caption(
        "🟢 正常　🟡 接近　🔴 已越过　⚪ 没有数据或尚未核查。自动检验每次打开都重新计算；文字红线由 Claude 在每次更新时核查。"
        "文字红线下的“线索”来自联邦公报：核查日期之后发布的算新线索，Claude 下次更新核查后不再算新。"
    )
    for title, lines in (("过热", v.overheat), ("论文破裂", v.thesis_broken)):
        st.subheader(title)
        if not lines:
            st.markdown("—")
            continue
        rows = [
            {
                "状态": RED_LINE_ICONS[r.state],
                "红线": r.text,
                "检验方式": ("文字（Claude 核查）" if r.written else "自动（每次打开重算）")
                + (" · 待复核" if r.review_due else ""),
                "现在的情况": r.message,
            }
            for r in lines
        ]
        st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
            column_config={
                "状态": st.column_config.TextColumn("状态", width="small"),
                "红线": st.column_config.TextColumn("红线", width="medium"),
                "检验方式": st.column_config.TextColumn("检验方式", width="medium"),
                "现在的情况": st.column_config.TextColumn("现在的情况", width="large"),
            },
        )
        for r in lines:
            if r.leads:
                leads_block(r)
    st.subheader("观察")
    st.markdown("\n".join(f"{i}. {w}" for i, w in enumerate(v.watch, 1)) or "—")


def _lead_line(d) -> str:
    return f"- {d.date} · {lead_type(d.type)} · {d.agencies}：[{d.title}]({d.url})"


def leads_block(r) -> None:
    """A written line's Federal Register leads: the new ones listed, older ones folded away."""
    new, older = r.leads[: r.new_leads], r.leads[r.new_leads :]  # newest first, so the new ones lead
    st.markdown(f"**{r.text}**")
    if new:
        st.markdown(f"新线索（{len(new)}）\n\n" + "\n".join(_lead_line(d) for d in new))
    if older:
        with st.expander(f"以前的线索（{len(older)}）"):
            st.markdown("\n".join(_lead_line(d) for d in older))


def quality_tab(t: str) -> None:
    q = guard(lambda: svc.quality(t))
    if q.reason:
        st.info(q.reason)
        return
    st.caption(
        f"截至 {q.as_of} 的 {q.form}。只作参考，不改变估值和红线。🟢 好　🟡 一般　🔴 差　⚪ 不适用或没有数据"
    )
    rows = [
        {
            "状态": QUALITY_ICONS[m.state],
            "指标": m.label,
            "数值": m.value,
            "标准": m.standard,
            "说明": m.note,
        }
        for m in q.measures
    ]
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={
            "状态": st.column_config.TextColumn("状态", width="small"),
            "指标": st.column_config.TextColumn("指标", width="small"),
            "数值": st.column_config.TextColumn("数值", width="small"),
            "标准": st.column_config.TextColumn("标准", width="small"),
            "说明": st.column_config.TextColumn("说明", width="large"),
        },
    )


def holders_tab(t: str) -> None:
    v = guard(lambda: svc.holders(t))
    st.caption(
        "参考信息，不影响估值和建议。机构申报在季度结束后 45 天内提交，数字已是 1.5–4.5 个月前的情况。"
    )
    st.markdown("**5% 以上的股东（SEC 13D / 13G）**")
    if not v.rows:
        st.info("没有 5% 以上股东的申报（只看最近一年保存的申报文件）。")
    else:
        rows = [
            {
                "持有人": r.filing.filer or "—",
                "比例": "—" if r.filing.percent is None else f"{r.filing.percent:g}%",
                "变化": r.change,
                "事件日": r.filing.event_date.isoformat() if r.filing.event_date else "—",
                "申报": r.filing.form.replace("SCHEDULE ", "").replace("SC ", ""),
                "链接": r.filing.url or None,
            }
            for r in v.rows
        ]
        st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
            column_config={"链接": st.column_config.LinkColumn("链接", display_text="filing")},
        )
    inst = v.institutions
    if inst is None or (inst.inst_pct is None and not inst.holders):
        st.info("Yahoo 没有这只股票的机构数据。")
        return
    dates = [h.reported for h in inst.holders if h.reported]
    as_of = f"，截至 {max(dates).isoformat()}" if dates else ""
    parts = []
    if inst.inst_pct is not None:
        parts.append(f"机构持股 {inst.inst_pct * 100:.0f}%")
    if inst.inst_count is not None:
        parts.append(f"{inst.inst_count:,} 家机构")
    st.markdown(f"**机构概况（Yahoo{as_of}）**：" + ("，".join(parts) if parts else "—"))
    if inst.holders:
        st.markdown("**前 10 大机构持有人**")
        rows = [
            {
                "持有人": h.name,
                "比例": "—" if h.pct_held is None else f"{h.pct_held * 100:.2f}%",
                "相比上季度": "—"
                if h.pct_change is None
                else f"{h.pct_change * 100:+.1f}%" + ("（本季减持）" if h.pct_change <= -0.10 else ""),
                "报告日期": h.reported.isoformat() if h.reported else "—",
            }
            for h in inst.holders
        ]
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("“本季减持”：这家机构的持股比上一季度少了 10% 以上。前 10 名多是指数基金，它们很少离场。")


tabs = st.tabs(["概况", "估值", "检验", "消息与财报", "论文与红线", "质量体检", "机构持仓"])
with tabs[0]:
    summary_tab(ticker)
with tabs[1]:
    valuation_tab(ticker)
with tabs[2]:
    checks_tab()
with tabs[3]:
    news_tab(ticker)
with tabs[4]:
    redlines_tab(ticker)
with tabs[5]:
    quality_tab(ticker)
with tabs[6]:
    holders_tab(ticker)
