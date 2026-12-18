"""Load research/<TICKER>/redlines.yaml (design: docs/superpowers/specs/2026-12-16-redlines-design.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import yaml

from vibetrader.valuation.params import SCENARIOS, _Loader, parse_number

REQUIRED = object()
# check type → field → (kind, default or REQUIRED); kind is float, int, "scenario" or "text" (upper-cased)
CHECK_TYPES: dict[str, dict[str, tuple[object, object]]] = {
    "price_above_value": {"scenario": ("scenario", REQUIRED)},
    "hot_momentum": {"rsi": (float, REQUIRED), "above_ma200": (float, REQUIRED)},
    "share_growth": {"max": (float, REQUIRED)},
    "revenue_growth": {"min": (float, REQUIRED), "quarters": (int, 2)},
    "cash_runway": {"min_years": (float, REQUIRED)},
    "insider_selling": {"min_usd": (float, REQUIRED), "days": (int, 90)},
    "crowd_optimism": {"above_target": (float, 0.0), "max_short": (float, 0.02)},
    "estimate_cuts": {"ratio": (float, 2.0), "min_drop": (float, 0.03)},
    "stablecoin_supply": {"coin": ("text", REQUIRED), "min": (float, REQUIRED), "days": (int, 90)},
}
STATES = ("ok", "near", "hit")
LEAD_SOURCES = (
    "federal_register",
)  # design: docs/superpowers/specs/2026-12-18-federal-register-leads-design.md
SECTIONS = {"overheat": "过热", "thesis_broken": "论文破裂"}
MAX_GROWTH_QUARTERS = 6  # facts.HISTORY_QUARTERS (10) covers 6 quarters plus their year-earlier matches
MAX_INSIDER_DAYS = 90  # Form 4s are downloaded for the last 90 days only (update.INSIDER_LOOKBACK_DAYS)


class RedLinesError(ValueError):
    """An unusable red-lines file; the message names the file, the line and the field."""


@dataclass(frozen=True)
class LineStatus:
    state: Literal["ok", "near", "hit"]
    checked: date
    note: str


@dataclass(frozen=True)
class LeadSearch:
    """Where to look for news that could change a written line (any one term matches)."""

    source: str
    terms: tuple[str, ...]
    agencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class RedLine:
    text: str
    check_type: str | None  # None: a written line, checked by Claude
    fields: dict[str, float | int | str] = field(default_factory=dict)
    status: LineStatus | None = None  # written lines only; None = not checked yet
    leads: tuple[LeadSearch, ...] = ()  # written lines only


@dataclass(frozen=True)
class RedLinesFile:
    ticker: str
    buy_reason: str
    overheat: list[RedLine]
    thesis_broken: list[RedLine]
    watch: list[str]


def redlines_path(research_dir: Path, ticker: str) -> Path:
    return Path(research_dir) / ticker.upper() / "redlines.yaml"


def list_redline_tickers(research_dir: Path | None) -> list[str]:
    """Tickers with a research/<TICKER>/redlines.yaml, sorted."""
    if research_dir is None or not Path(research_dir).is_dir():
        return []
    return sorted(d.name.upper() for d in Path(research_dir).iterdir() if (d / "redlines.yaml").is_file())


def redline_coins(research_dir: Path | None) -> list[str]:
    """Stablecoins named by a `stablecoin_supply` line in any readable red-lines file, sorted."""
    coins = set()
    for tk in list_redline_tickers(research_dir):
        try:
            rf = load_redlines(redlines_path(Path(research_dir), tk))
        except RedLinesError:
            continue  # the stock's tab shows the error
        for line in [*rf.overheat, *rf.thesis_broken]:
            if line.check_type == "stablecoin_supply":
                coins.add(line.fields["coin"])
    return sorted(coins)


def lead_searches(research_dir: Path | None) -> list[tuple[str, str, LeadSearch]]:
    """(ticker, line text, search) for every `leads` search in any readable red-lines file, by ticker then file order."""
    out = []
    for tk in list_redline_tickers(research_dir):
        try:
            rf = load_redlines(redlines_path(Path(research_dir), tk))
        except RedLinesError:
            continue  # the stock's tab shows the error
        for line in [*rf.overheat, *rf.thesis_broken]:
            out += [(tk, line.text, s) for s in line.leads]
    return out


class _Reader:
    def __init__(self, path: Path):
        self.path = path
        self.short = (
            f"{path.parent.name}/{path.name}"  # research/<T>/redlines.yaml without the machine's folders
        )

    def fail(self, where: str, problem: str) -> RedLinesError:
        return RedLinesError(f"{self.short}：{where}：{problem}")

    def day(self, raw: object, where: str) -> date:
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            raise self.fail(where, f"不是日期（YYYY-MM-DD）：{raw!r}") from None

    def value(self, kind: object, raw: object, where: str) -> float | int | str:
        if kind == "text":
            text = str(raw).strip().upper()
            if not text:
                raise self.fail(where, "不能为空")
            return text
        if kind == "scenario":
            if str(raw) not in SCENARIOS:
                raise self.fail(where, f"必须是以下之一：{'、'.join(SCENARIOS)}")
            return str(raw)
        try:
            number = parse_number(raw)
        except ValueError:
            raise self.fail(where, f"不是数字：{raw!r}") from None
        if kind is int:
            if number != int(number) or number <= 0:
                raise self.fail(where, f"必须是大于 0 的整数：{raw!r}")
            return int(number)
        return number

    def check(self, raw: object, where: str) -> tuple[str, dict]:
        if not isinstance(raw, dict):
            raise self.fail(where, "应写成带 type 的映射")
        kind = str(raw.get("type", ""))
        if kind not in CHECK_TYPES:
            raise self.fail(f"{where}.type", f"必须是以下之一：{'、'.join(CHECK_TYPES)}")
        spec = CHECK_TYPES[kind]
        extra = set(raw) - set(spec) - {"type"}
        if extra:
            raise self.fail(f"{where}.{min(extra)}", f"{kind} 没有这个字段")
        fields = {}
        for name, (vkind, default) in spec.items():
            if name not in raw or raw[name] is None:
                if default is REQUIRED:
                    raise self.fail(f"{where}.{name}", "缺少")
                fields[name] = default
            else:
                fields[name] = self.value(vkind, raw[name], f"{where}.{name}")
        if kind == "revenue_growth" and not 1 <= fields["quarters"] <= MAX_GROWTH_QUARTERS:
            problem = f"至少 1、最多 {MAX_GROWTH_QUARTERS} 个季度（季度收入只保存最近 {MAX_GROWTH_QUARTERS} 个季度的同比数据）"
            raise self.fail(f"{where}.quarters", problem)
        if kind == "insider_selling" and fields["days"] > MAX_INSIDER_DAYS:
            problem = f"最多 {MAX_INSIDER_DAYS} 天（只下载最近 {MAX_INSIDER_DAYS} 天的内部人士申报）"
            raise self.fail(f"{where}.days", problem)
        return kind, fields

    def status(self, raw: object, where: str) -> LineStatus:
        if not isinstance(raw, dict):
            raise self.fail(where, "应写成包含 state、checked、note 的映射")
        state = str(raw.get("state", ""))
        if state not in STATES:
            raise self.fail(f"{where}.state", f"必须是以下之一：{'、'.join(STATES)}")
        if raw.get("checked") is None:
            raise self.fail(f"{where}.checked", "缺少")
        return LineStatus(state, self.day(raw["checked"], f"{where}.checked"), str(raw.get("note") or ""))  # type: ignore[arg-type]

    def words(self, raw: object, where: str, required: bool) -> tuple[str, ...]:
        if raw is None and not required:
            return ()
        if raw is None:
            raise self.fail(where, "缺少")
        if not isinstance(raw, list):
            raise self.fail(where, "应写成列表")
        words = tuple(str(x).strip() for x in raw)
        if (required and not words) or any(not w for w in words):
            raise self.fail(where, "不能为空")
        return words

    def leads(self, raw: object, where: str) -> tuple[LeadSearch, ...]:
        if raw is None:
            return ()
        if not isinstance(raw, list):
            raise self.fail(where, "应写成列表")
        out = []
        for i, item in enumerate(raw):
            at = f"{where}第 {i + 1} 项"
            if not isinstance(item, dict):
                raise self.fail(at, "应写成带 source 和 terms 的映射")
            extra = set(item) - {"source", "terms", "agencies"}
            if extra:
                raise self.fail(f"{at}.{min(extra)}", "没有这个字段（只能写 source、terms、agencies）")
            source = str(item.get("source", ""))
            if source not in LEAD_SOURCES:
                raise self.fail(f"{at}.source", f"必须是以下之一：{'、'.join(LEAD_SOURCES)}")
            terms = self.words(item.get("terms"), f"{at}.terms", required=True)
            agencies = self.words(item.get("agencies"), f"{at}.agencies", required=False)
            out.append(LeadSearch(source, terms, agencies))
        return tuple(out)

    def lines(self, raw: object, key: str) -> list[RedLine]:
        label = SECTIONS[key]
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise self.fail(label, "应写成列表")
        out = []
        for i, item in enumerate(raw):
            at = f"{label}第 {i + 1} 条"
            if not isinstance(item, dict):
                raise self.fail(at, "应写成带 text 的映射")
            text = str(item.get("text") or "").strip()
            if not text:
                raise self.fail(at, "缺少文字（text）")
            if item.get("check") is not None and item.get("status") is not None:
                raise self.fail(at, "同时有 check 和 status；自动检验不写 status")
            if item.get("check") is not None and item.get("leads") is not None:
                raise self.fail(at, "自动检验不写 leads；线索只用于文字红线")
            if item.get("check") is not None:
                kind, fields = self.check(item["check"], f"{at}的 check")
                out.append(RedLine(text, kind, fields))
            else:
                raw_status = item.get("status")
                status = self.status(raw_status, f"{at}的 status") if raw_status is not None else None
                leads = self.leads(item.get("leads"), f"{at}的 leads")
                out.append(RedLine(text, None, {}, status, leads))
        return out

    def strings(self, raw: object, where: str) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise self.fail(where, "应写成列表")
        return [str(x) for x in raw]


def load_redlines(path: Path) -> RedLinesFile:
    path = Path(path)
    r = _Reader(path)
    if not path.exists():
        raise r.fail("文件", "找不到")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise r.fail("文件", "不是 UTF-8 编码，请用 UTF-8 保存") from None
    try:
        doc = yaml.load(text, Loader=_Loader)  # _Loader is a SafeLoader
    except yaml.YAMLError as e:
        raise r.fail("文件", f"不是有效的 YAML（{e}）") from None
    except ValueError as e:  # a date YAML reads as one but cannot build, e.g. 2026-13-01
        raise r.fail("文件", f"有无效的日期（{e}）") from None
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise r.fail("文件", "内容应是字段映射")
    return RedLinesFile(
        ticker=str(doc.get("ticker") or path.parent.name).strip().upper(),
        buy_reason=str(doc.get("buy_reason") or "").strip(),
        overheat=r.lines(doc.get("overheat"), "overheat"),
        thesis_broken=r.lines(doc.get("thesis_broken"), "thesis_broken"),
        watch=r.strings(doc.get("watch"), "watch"),
    )
