import shutil
from pathlib import Path

import pytest

from vibetrader.valuation.__main__ import main

FIXTURE = Path(__file__).parent / "fixtures" / "rklb_2026-09-23.yaml"


@pytest.fixture
def research(tmp_path, monkeypatch):
    folder = tmp_path / "research"
    (folder / "RKLB").mkdir(parents=True)
    shutil.copy(FIXTURE, folder / "RKLB" / "valuation.yaml")
    monkeypatch.setenv("VIBETRADER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIBETRADER_RESEARCH_DIR", str(folder))
    return folder


def test_cli_prints_report_with_file_price(research, capsys):
    assert main(["rklb"]) == 0
    out = capsys.readouterr().out
    assert "# RKLB 估值更新" in out and "$45.71" in out and "参数文件价格" in out


def test_cli_what_if_price_and_write(research, capsys):
    assert main(["RKLB", "--price", "92", "--write"]) == 0
    out = capsys.readouterr().out
    assert "介于「需验证区间」与「牛市定价」之间" in out
    written = list((research / "RKLB" / "reports").glob("*-whatif-92.md"))
    assert len(written) == 1 and str(written[0]) in out


def test_cli_lists_tickers(research, capsys):
    assert main([]) == 0
    assert capsys.readouterr().out.split() == ["RKLB"]


def test_cli_unknown_ticker(research, capsys):
    assert main(["ZZZZ"]) == 2
    assert "not found" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["nan", "0", "-5"])
def test_cli_rejects_bad_price(research, capsys, bad):
    with pytest.raises(SystemExit):
        main(["RKLB", "--price", bad])


def test_cli_facts(research, capsys):
    import json

    from vibetrader.market.facts import parse_company_facts
    from vibetrader.store.sqlite import PriceStore

    assert main(["RKLB", "--facts"]) == 0
    assert "还没有 RKLB 的 SEC 财报数据" in capsys.readouterr().out

    doc = json.loads(
        (Path(__file__).parent / "fixtures" / "companyfacts_sample.json").read_text(encoding="utf-8")
    )
    PriceStore(research.parent / "data" / "market.db").replace_facts("RKLB", parse_company_facts("RKLB", doc))
    assert main(["RKLB", "--facts"]) == 0
    out = capsys.readouterr().out
    assert "现金" in out and "$2.13B" in out and "比现在" in out
    assert main(["RKLB"]) == 0
    assert "最新财报数据（SEC）" in capsys.readouterr().out


def test_cli_file_same_as_normal(research, capsys):
    assert main(["RKLB"]) == 0
    normal = capsys.readouterr().out
    assert main(["RKLB", "--file", str(research / "RKLB" / "valuation.yaml")]) == 0
    assert capsys.readouterr().out == normal


def test_cli_file_missing(research, capsys):
    assert main(["RKLB", "--file", "nope.yaml"]) == 2


def test_cli_file_refuses_write(research):
    with pytest.raises(SystemExit):
        main(["RKLB", "--file", str(research / "RKLB" / "valuation.yaml"), "--write"])


def test_cli_changes_without_data(research, capsys):
    assert main(["RKLB", "--changes"]) == 0
    out = capsys.readouterr().out
    assert "# RKLB 自 2026-09-22 以来的变化" in out and "没有已保存的收盘价" in out
    assert "还没有红线文件。" in out  # watch lists moved to redlines.yaml


def test_cli_changes_excludes_other_modes(research):
    with pytest.raises(SystemExit):
        main(["RKLB", "--changes", "--write"])


def test_cli_read_filing_unknown(research, capsys):
    assert main(["RKLB", "--read-filing", "0001-26-000001"]) == 2
    assert "update" in capsys.readouterr().err
