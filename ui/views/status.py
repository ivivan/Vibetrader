import streamlit as st

from ui.common import get_service, guard

svc = get_service()
st.title("数据状态")
st.caption(f"数据文件夹：{svc.settings.data_dir.resolve()}")
if not svc.sec_configured():
    st.warning(
        f"SEC 申报文件已关闭：{svc.sec_problem()}。\n\n"
        "SEC 要求每次请求都附带联系人：新建 "
        f"`{svc.settings.settings_path}`，内容为\n\n"
        '```toml\n[sec]\ncontact = "Your Name you@yourmail.com"\n```\n\n'
        "（参考 `examples/settings.toml`）。联系人只会发送给 sec.gov。"
    )

if st.button("更新价格", type="primary"):
    with st.spinner("正在获取价格和财报日期（Yahoo）以及申报文件（SEC）……"):
        report = guard(svc.run_update)
    for r in report.failed:
        st.error(f"{r.ticker}: {r.message}")
    ok = len(report.results) - len(report.failed)
    st.success(f"{len(report.results)} 项更新中成功 {ok} 项。")

status = svc.data_status()
latest = svc.latest_day()
st.caption(f"已保存的最新交易日：{latest or '无'}")
if status.empty:
    st.info("还没有获取过数据。点击「更新价格」。")
else:
    st.dataframe(
        status.style.apply(
            lambda row: (
                ["background-color: #fff4d6" if row["stale"] or row["ok"] is False else ""] * len(row)
            ),
            axis=1,
        ),
        hide_index=True,
        column_config={
            "ticker": st.column_config.TextColumn("项目"),
            "last_date": st.column_config.DateColumn("最新价格日期"),
            "last_fetch_at": st.column_config.TextColumn("最近获取时间"),
            "ok": st.column_config.CheckboxColumn("成功"),
            "message": st.column_config.TextColumn("信息", width="large"),
            "kind": st.column_config.TextColumn("类别"),
            "stale": st.column_config.CheckboxColumn("过期"),
        },
    )
