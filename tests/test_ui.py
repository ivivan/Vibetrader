from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from vibetrader.config import Settings
from vibetrader.market.events import FakeEvents
from vibetrader.market.provider import FakeProvider
from vibetrader.models import EarningsEvent, Filing
from vibetrader.services import Service

UI = Path(__file__).resolve().parents[1] / "ui"
PAGES = ["overview.py", "stock.py", "daily.py", "status.py", "risk.py", "calls.py"]
FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"
HEADER = "ticker,shares,avg_cost,sector,account,updated,note\n"
TODAY = date.today()


def _bars(base):
    days = pd.bdate_range(TODAY - timedelta(days=400), TODAY).date
    return pd.DataFrame({"date": days, "open": base, "high": base, "low": base, "close": base, "volume": 1.0})


def _data_dir(tmp_path, holdings, update=True):
    (tmp_path / "holdings.csv").write_text(HEADER + holdings, encoding="utf-8")
    (tmp_path / "watchlist.csv").write_text("ticker,note\nAMZN,\n", encoding="utf-8")
    if update:
        bars = {t: _bars(b) for t, b in {"AAPL": 100, "SPY": 400, "QQQ": 300, "AMZN": 50}.items()}
        last = bars["AAPL"]["date"].iloc[-1]
        soon = datetime.combine(TODAY + timedelta(days=5), datetime.min.time(), ZoneInfo("America/New_York"))
        events = FakeEvents(
            earnings={"AAPL": [EarningsEvent("AAPL", soon.replace(hour=16), 1.5, None, None)]},
            filings={
                "AAPL": [Filing("AAPL", 1, "a1", "8-K", last, None, "2.02", "Current report", "https://x")]
            },
        )
        Service(Settings(tmp_path), provider=FakeProvider(bars), events=(events, events)).run_update()
    return tmp_path


GOOD = "AAPL,10,90,科技,broker-a,,\nCASH,9000,,现金,broker-a,,\n"


@pytest.fixture(autouse=True)
def research(tmp_path, monkeypatch):
    """Pages read research/ from VIBETRADER_RESEARCH_DIR: never the repo's real folder in tests."""
    folder = tmp_path / "research"
    (folder / "RKLB").mkdir(parents=True)
    (folder / "RKLB" / "valuation.yaml").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "RKLB" / "changelog.md").write_text("| 日期 | 新信息 |\n|---|---|\n", encoding="utf-8")
    monkeypatch.setenv("VIBETRADER_RESEARCH_DIR", str(folder))
    return folder


@pytest.fixture
def populated(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD)))


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(populated, page):
    at = AppTest.from_file(str(UI / "views" / page)).run(timeout=30)
    assert not at.exception, at.exception


def test_main_app_renders(populated):
    at = AppTest.from_file(str(UI / "streamlit_app.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "总览"  # the overview is the default page


def _tickers(at):
    return {t for df in at.dataframe if "ticker" in df.value.columns for t in df.value["ticker"]}


def test_overview_renders_holdings_and_watch(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "总览"
    assert {"AAPL", "AMZN", "RKLB"} <= _tickers(at)  # held, watchlist, valuation-only
    assert [h.value for h in at.subheader][:3] == ["今天要看的", "持仓", "观察"]


def test_overview_focus_first_run(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert any("还没有上一次更新的记录" in c.value for c in at.caption)
    assert any("AAPL" in m.value and "5 天后发布财报（盘后）" in m.value for m in at.markdown)
    assert not any("其余" in m.value for m in at.markdown)  # no comparison was made: never "没有变化"


def test_overview_focus_lists_change(populated, tmp_path):
    from dataclasses import replace

    from vibetrader.store.sqlite import PriceStore

    store = PriceStore(Settings(tmp_path).db_path)
    _, today_rows = store.focus_snapshot_before(date(2100, 1, 1))  # the update's own snapshot
    baseline = [replace(r, band="基准区间") if r.ticker == "AAPL" else r for r in today_rows]
    store.save_focus_snapshot(date(2000, 1, 3), baseline)
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    line = next(m.value for m in at.markdown if "价格带" in m.value)
    assert "[AAPL](/stock?t=AAPL)" in line and "基准区间 → —" in line and "持仓" in line
    assert any("与 2000-01-03 相比" in c.value for c in at.caption)
    assert any("其余" in m.value and "没有变化" in m.value for m in at.markdown)


def test_overview_shows_bad_file_note(populated, research):
    (research / "RKLB" / "valuation.yaml").write_text("ticker: RKLB\n", encoding="utf-8")
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception and any("估值文件有误" in w.value for w in at.warning)


@pytest.mark.parametrize("page", ["overview.py", "stock.py", "daily.py"])
def test_pages_with_empty_store_show_info(tmp_path, monkeypatch, page):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD, update=False)))
    at = AppTest.from_file(str(UI / "views" / page)).run(timeout=30)
    assert not at.exception and len(at.info) > 0


def test_ledger_error_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD)))
    (tmp_path / "holdings.csv").write_text(HEADER + "AAPL,abc,90,,,,\n", encoding="utf-8")
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception and any("holdings.csv 有问题" in e.value for e in at.error)


def test_service_not_cached_across_reruns(tmp_path, monkeypatch):
    """A cached Service outlives code reloads and keeps running old code after edits."""
    from ui.common import get_service

    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(tmp_path))
    assert get_service() is not get_service()


def test_daily_shows_earnings_and_filings(populated):
    at = AppTest.from_file(str(UI / "views" / "daily.py")).run(timeout=30)
    heads = [h.value for h in at.subheader]
    assert any("财报" in h for h in heads) and any("SEC 申报" in h for h in heads)
    assert not at.exception


def test_status_explains_missing_sec_contact(populated):
    at = AppTest.from_file(str(UI / "views" / "status.py")).run(timeout=30)
    assert any("settings.toml" in w.value for w in at.warning)


def test_status_page_survives_malformed_settings(populated, monkeypatch):
    import os

    data = Path(os.environ["VIBETRADER_DATA_DIR"])
    (data / "settings.toml").write_text("[sec]\ncontact = Jo jo@mail.test\n", encoding="utf-8")
    at = AppTest.from_file(str(UI / "views" / "status.py")).run(timeout=30)
    assert not at.exception and any("not valid" in w.value for w in at.warning)


def _stock(t):
    at = AppTest.from_file(str(UI / "views" / "stock.py"))
    at.query_params["t"] = t
    return at.run(timeout=30)


TABS = ["概况", "估值", "检验", "消息与财报", "论文与红线", "质量体检", "机构持仓"]


@pytest.mark.parametrize(
    "t", ["AAPL", "RKLB", "AMZN", "rklb"]
)  # held, valuation-only, watch-only, lower case
def test_stock_page_tabs_render(populated, t):
    at = _stock(t)
    assert not at.exception, at.exception
    assert [tab.label for tab in at.tabs] == TABS
    assert at.selectbox[0].value == t.upper()


def test_stock_page_without_valuation_says_so(populated):
    at = _stock("AAPL")
    assert not at.exception, at.exception
    assert any("还没有估值文件" in i.value for i in at.info)
    assert any("SEC 财报数据" in c.value for c in at.caption)
    assert any(m.label == "持股" for m in at.metric)


def test_stock_page_bad_file_keeps_other_tabs(populated, research):
    (research / "RKLB" / "valuation.yaml").write_text("ticker: RKLB\n", encoding="utf-8")
    at = _stock("RKLB")
    assert not at.exception, at.exception
    assert any("估值文件有误" in e.value for e in at.error)
    assert any(h.value.startswith("SEC 申报文件") for h in at.subheader)


def test_stock_page_unknown_ticker_falls_back(populated):
    at = _stock("ZZZZ")
    assert not at.exception and at.selectbox[0].value == "AAPL"
    assert any("ZZZZ" in i.value for i in at.info)


def test_stock_page_shows_changes_since_valuation(populated):
    at = _stock("RKLB")
    assert any(h.value == "自估值以来的变化" for h in at.subheader)


def test_valuation_page_shows_rklb(populated):
    at = _stock("RKLB")
    assert not at.exception, at.exception
    assert at.selectbox[0].value == "RKLB"
    assert any("$45.71" in str(df.value.values) for df in at.dataframe)
    assert any("参数文件中的价格" in w.value for w in at.warning)  # no stored RKLB close → file price


def test_valuation_page_writes_report(populated, research):
    at = _stock("RKLB")
    next(b for b in at.button if b.label == "写报告").click().run(timeout=30)
    assert not at.exception
    assert list((research / "RKLB" / "reports").glob("*-recompute.md"))


def test_valuation_page_bad_file(populated, research):
    (research / "RKLB" / "valuation.yaml").write_text("ticker: RKLB\n", encoding="utf-8")
    at = _stock("RKLB")
    assert not at.exception and any("as_of" in e.value for e in at.error)


def test_valuation_page_no_files(populated, research):
    import shutil

    shutil.rmtree(research / "RKLB")
    at = _stock("RKLB")
    assert not at.exception and len(at.info) > 0


def _seed_facts(data_dir):
    import json

    from vibetrader.market.facts import parse_company_facts
    from vibetrader.store.sqlite import PriceStore

    doc = json.loads(
        (Path(__file__).parent / "fixtures" / "companyfacts_sample.json").read_text(encoding="utf-8")
    )
    PriceStore(data_dir / "market.db").replace_facts("RKLB", parse_company_facts("RKLB", doc))


def test_valuation_page_shows_facts_and_reality(populated, tmp_path):
    _seed_facts(tmp_path)
    at = _stock("RKLB")
    assert not at.exception, at.exception
    heads = [h.value for h in at.subheader]
    assert any("SEC" in h for h in heads) and any(h == "现实检验" for h in heads)
    assert any("$2.13B" in str(df.value.values) for df in at.dataframe)
    assert any("比现在" in m.value for m in at.markdown)


def test_valuation_page_explains_missing_facts(populated):
    at = _stock("RKLB")
    assert any("SEC" in c.value for c in at.caption)


def test_valuation_page_shows_version_bands_and_implied(populated, research):
    (research / "RKLB" / "changelog.md").write_text(
        "| 日期 | 新信息 | 置信度 |\n|---|---|---|\n| 2026-09-23 | 转录报告 | 中 |\n", encoding="utf-8"
    )
    at = _stock("RKLB")
    assert not at.exception, at.exception
    assert any("参数版本 2026-09-23" in h.value for h in at.subheader)
    assert any("远期 EV/Sales" in i.value for i in at.info)
    assert any("2026-09-23" in i.value and "转录报告" in i.value for i in at.info)
    bands = [df.value for df in at.dataframe if "价格带" in df.value.columns]
    assert bands and bands[0]["范围"].tolist()[2] == "$65–$85"
    assert any("现价" in h.value and "意味着什么" in h.value for h in at.subheader)
    assert any("高于牛市" in m.value for m in at.markdown)


def test_no_legacy_pages_folder():
    """A `pages/` folder next to the entry script switches Streamlit to its legacy multipage mode: the entry script
    (st.navigation, set_page_config(layout="wide")) never runs and pages render narrow under file names."""
    assert not (UI / "pages").exists()
    assert (UI / "views" / "stock.py").exists()


def test_valuation_page_shows_cash_check(populated, tmp_path):
    _seed_facts(tmp_path)
    at = _stock("RKLB")
    assert not at.exception, at.exception
    assert any(h.value == "现金流检验" for h in at.subheader)
    assert any("只作对照" in c.value for c in at.caption)


@pytest.mark.parametrize("page,title", [("daily.py", "每日复盘"), ("status.py", "数据状态")])
def test_pages_have_chinese_titles(populated, page, title):
    at = AppTest.from_file(str(UI / "views" / page)).run(timeout=30)
    assert not at.exception and at.title[0].value == title


def test_stock_page_switches_every_time(populated):
    at = _stock("AAPL")
    for t in ["AMZN", "RKLB", "AAPL", "AMZN"]:
        at.selectbox[0].select(t).run(timeout=30)
        assert at.selectbox[0].value == t and at.query_params["t"] == t


def test_overview_allocation_by_sector(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    at.radio[0].set_value("按行业").run(timeout=30)
    assert not at.exception, at.exception


def test_daily_without_history_explains(populated):
    at = AppTest.from_file(str(UI / "views" / "daily.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert any("攒够两天后显示" in c.value for c in at.caption)  # one update so far → one snapshot


def test_stock_summary_shows_sector_not_realized(populated):
    at = _stock("AAPL")
    labels = [m.label for m in at.metric]
    assert "行业" in labels and "已实现盈亏" not in labels


def test_no_trades_page():
    assert not (UI / "views" / "trades.py").exists()


AAPL_REDLINES = """
buy_reason: 测试买入理由
overheat:
  - text: 股价高于牛市情景价值
    check: {type: price_above_value, scenario: bull}
thesis_broken:
  - text: 核心产品被禁售
    status: {state: hit, checked: 2020-01-01, note: 已发生}
watch:
  - 下一季财报
"""


def _markdown(at) -> str:
    return "\n".join(m.value for m in at.markdown)


def test_redlines_tab_shows_lines(populated, research):
    (research / "AAPL").mkdir()
    (research / "AAPL" / "redlines.yaml").write_text(AAPL_REDLINES, encoding="utf-8")
    at = _stock("AAPL")
    assert not at.exception, at.exception
    text = _markdown(at)
    assert "测试买入理由" in text and "下一季财报" in text
    assert [h.value for h in at.subheader if h.value in ("过热", "论文破裂")] == ["过热", "论文破裂"]
    cols = ["状态", "红线", "检验方式", "现在的情况"]
    tables = [d.value for d in at.dataframe if list(d.value.columns) == cols]
    assert len(tables) == 2
    hot, thesis = (t.iloc[0] for t in tables)
    assert (hot["状态"], hot["红线"], hot["检验方式"]) == (
        "⚪",
        "股价高于牛市情景价值",
        "自动（每次打开重算）",
    )
    assert (thesis["状态"], thesis["红线"]) == ("🔴", "核心产品被禁售")
    assert thesis["检验方式"] == "文字（Claude 核查） · 待复核"  # an 8-K came after the 2020 check
    assert thesis["现在的情况"] == "2020-01-01 核查：已发生"


def test_summary_tab_shows_redline_counts(populated, research):
    (research / "AAPL").mkdir()
    (research / "AAPL" / "redlines.yaml").write_text(AAPL_REDLINES, encoding="utf-8")
    at = _stock("AAPL")
    assert any("过热 ⚪ 0/1 · 论文 🔴 1/1" in m.value for m in at.markdown)


def test_redlines_tab_without_file(populated):
    at = _stock("AAPL")
    assert any("还没有红线" in i.value for i in at.info)


def test_redlines_tab_bad_file(populated, research):
    (research / "AAPL").mkdir()
    (research / "AAPL" / "redlines.yaml").write_text("overheat: 3\n", encoding="utf-8")
    at = _stock("AAPL")
    assert not at.exception, at.exception
    assert any(e.value.startswith("红线文件有误") for e in at.error)


def test_valuation_tab_points_to_redlines(populated):
    at = _stock("RKLB")
    assert any("观察项与证伪条件已移到「论文与红线」" in m.value for m in at.markdown)


def test_overview_has_redline_columns(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    held = at.dataframe[0].value
    assert {"overheat", "thesis"} <= set(held.columns)
    assert held.set_index("ticker").loc["AAPL", "overheat"] == "—（未写）"


def test_quality_tab_shows_measures(populated, tmp_path):
    _seed_facts(tmp_path)
    at = _stock("RKLB")
    assert not at.exception, at.exception
    cols = ["状态", "指标", "数值", "标准", "说明"]
    tables = [d.value for d in at.dataframe if list(d.value.columns) == cols]
    assert len(tables) == 1 and len(tables[0]) == 8
    assert tables[0]["指标"].iloc[0] == "毛利率"
    assert any("只作参考，不改变估值和红线。" in c.value for c in at.caption)


def test_quality_tab_without_facts(populated):
    at = _stock("AAPL")
    assert not at.exception, at.exception
    assert any("SEC 财报数据" in i.value for i in at.info)


def test_overview_shows_quality_column(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert "quality" in at.dataframe[0].value.columns


def test_overview_shows_move_column(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert "move" in at.dataframe[0].value.columns


def test_daily_shows_move_column(populated):
    at = AppTest.from_file(str(UI / "views" / "daily.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert any("move" in d.value.columns for d in at.dataframe)


def test_news_tab_shows_recent_moves(populated):
    at = _stock("AAPL")
    assert not at.exception, at.exception
    assert any(h.value == "最近的异动" for h in at.subheader)
    assert any("最近 30 个交易日没有异动" in c.value for c in at.caption)


def test_checks_tab_shows_flip_test(populated):
    at = _stock("RKLB")
    assert not at.exception, at.exception
    assert any(h.value == "翻转测试" for h in at.subheader)


def test_overview_shows_review_column(populated):
    at = AppTest.from_file(str(UI / "views" / "overview.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert "review" in at.dataframe[0].value.columns


def test_summary_tab_shows_review_line(populated):
    at = _stock("RKLB")  # valued in the fixture
    assert not at.exception, at.exception
    assert any(m.value.startswith("**建议：**") for m in at.markdown)


def test_risk_page_shows_table(populated):
    at = AppTest.from_file(str(UI / "views" / "risk.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "风险"
    assert any("daily_sd" in d.value.columns for d in at.dataframe)


def test_navigation_has_risk_page():
    assert 'title="风险"' in (UI / "streamlit_app.py").read_text(encoding="utf-8")


def test_risk_page_before_first_update_says_no_prices(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD, update=False)))
    at = AppTest.from_file(str(UI / "views" / "risk.py")).run(timeout=30)
    assert not at.exception
    assert [i.value for i in at.info] == ["还没有价格数据。打开「数据状态」页，点击「更新价格」。"]


def test_redlines_tab_shows_leads(populated, research, tmp_path):
    from vibetrader.models import LeadDoc
    from vibetrader.store.sqlite import PriceStore

    (research / "AAPL").mkdir()
    (research / "AAPL" / "redlines.yaml").write_text(
        "thesis_broken:\n  - text: 核心产品被禁售\n    status: {state: ok, checked: 2026-12-10, note: 没有}\n",
        encoding="utf-8",
    )
    store = PriceStore(Settings(tmp_path).db_path)
    new = LeadDoc(
        "n1",
        date(2026, 12, 12),
        "Proposed Rule",
        "Food and Drug Administration",
        "新规则",
        None,
        "https://fr/n1",
    )
    old = LeadDoc(
        "o1", date(2026, 12, 1), "Notice", "Food and Drug Administration", "旧通知", None, "https://fr/o1"
    )
    store.save_leads("AAPL", "核心产品被禁售", [new, old])
    at = _stock("AAPL")
    assert not at.exception, at.exception
    text = _markdown(at)
    assert "新线索（1）" in text
    assert "2026-12-12 · 规则提案 · Food and Drug Administration：[新规则](https://fr/n1)" in text
    assert [e.label for e in at.expander if e.label.startswith("以前的线索")] == ["以前的线索（1）"]
    assert "[旧通知](https://fr/o1)" in text


def test_calls_page_renders(populated):
    at = AppTest.from_file(str(UI / "views" / "calls.py")).run(timeout=30)
    assert not at.exception, at.exception
    assert at.title[0].value == "判断复核"
    assert [h.value for h in at.subheader] == ["按建议", "红线", "每一次判断"]
    assert any("超额收益" in c.value for c in at.caption)


def test_calls_page_without_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(_data_dir(tmp_path, GOOD, update=False)))
    at = AppTest.from_file(str(UI / "views" / "calls.py")).run(timeout=30)
    assert not at.exception, at.exception


def test_calls_in_navigation():
    text = (UI / "streamlit_app.py").read_text(encoding="utf-8")
    assert text.index('"views/daily.py"') < text.index('"views/calls.py"') < text.index('"views/status.py"')


def _seed_holders(data_dir):
    from datetime import date as d
    from datetime import datetime as dt

    from vibetrader.models import HolderFiling, InstitutionHolder, InstitutionSnapshot
    from vibetrader.store.sqlite import PriceStore

    s = PriceStore(data_dir / "market.db")
    now = dt(2026, 12, 18, 18)
    s.save_holder_filing(
        HolderFiling(
            "AAPL",
            "a",
            "SCHEDULE 13G",
            d(2026, 5, 1),
            d(2026, 3, 31),
            "FMR LLC",
            1e8,
            6.1,
            True,
            "https://sec/a",
        ),
        now,
    )
    s.save_holder_filing(
        HolderFiling(
            "AAPL",
            "b",
            "SCHEDULE 13G/A",
            d(2026, 11, 5),
            d(2026, 9, 30),
            "FMR LLC",
            5e7,
            3.8,
            True,
            "https://sec/b",
        ),
        now,
    )
    s.save_institutions(
        InstitutionSnapshot(
            "AAPL",
            d(2026, 12, 18),
            0.81132,
            1988,
            (
                InstitutionHolder("Blackrock Inc.", d(2026, 9, 30), 0.0895, 71029610, 0.0478),
                InstitutionHolder("Some Fund", d(2026, 9, 30), 0.02, 1000, -0.25),
            ),
        )
    )


def _texts(at):
    out = [c.value for c in at.caption] + [m.value for m in at.markdown] + [i.value for i in at.info]
    for df in at.dataframe:
        out += [str(v) for v in df.value.astype(str).to_numpy().ravel()]
    return "\n".join(out)


def test_holders_tab_shows_both_tables(populated, tmp_path):
    _seed_holders(tmp_path)
    at = _stock("AAPL")
    assert not at.exception, at.exception
    text = _texts(at)
    for needle in [
        "5% 以上的股东",
        "FMR LLC",
        "降到 5% 以下",
        "机构持股 81%",
        "1,988 家机构",
        "Blackrock Inc.",
        "本季减持",
        "参考信息，不影响估值和建议",
    ]:
        assert needle in text, needle


def test_holders_tab_without_data(populated):
    at = _stock("AMZN")
    assert not at.exception, at.exception
    text = _texts(at)
    assert "没有 5% 以上股东的申报" in text
    assert "Yahoo 没有这只股票的机构数据" in text


def test_stock_page_shows_order_levels(populated):
    at = _stock("AAPL")
    assert not at.exception, at.exception
    text = _texts(at)
    for needle in ["挂单参考", "1 天内成交率", "不是建议价"]:
        assert needle in text, needle
    assert [e.label for e in at.expander][:1] == ["K 线与指标"]
