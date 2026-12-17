"""Holding review (持仓复核): one verdict per valued stock from fixed rules, with plain-Chinese reasons.

Rules, in order (design: docs/superpowers/specs/2026-12-17-holding-review-design.md):
1. a red line crossed → trim;
2. the valuation can't be trusted (no file, bad file, no price, no band, an input error) → no verdict;
3. the stock's own price band decides; red lines that can't be checked cap "add" at "hold".
Position size never counts. Reference only: nothing here edits a file or trades.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from vibetrader.redlines.checks import LineResult
from vibetrader.valuation.engine import ValuationResult

VerdictKind = Literal["add", "hold", "trim"]
LABELS: dict[VerdictKind, tuple[str, str]] = {
    "add": ("可以加仓", "可以买入"),
    "hold": ("继续持有", "继续观察"),
    "trim": ("考虑减仓", "暂不买入"),
}
NO_VERDICT = "—"
ENDINGS: dict[VerdictKind, str] = {
    "add": "只需要基准情景兑现",
    "hold": "需要事情往好的方向发展",
    "trim": "已经按牛市情景定价",
}
# the five labels the owner's files use, plus engine.default_bands' names (same meaning)
BAND_KIND: dict[str, VerdictKind] = {
    "明显悲观": "add",
    "基准区间": "add",
    "悲观定价": "add",
    "合理区间": "add",
    "需验证区间": "hold",
    "牛市定价": "trim",
    "全面成功": "trim",
    "充分乐观定价": "trim",
}
_BETWEEN = re.compile(r"^介于「(.+)」与「(.+)」之间$")
_BELOW = re.compile(r"^低于「.+」$")
_ABOVE = re.compile(r"^高于「.+」$")


@dataclass(frozen=True)
class Verdict:
    kind: VerdictKind | None  # None: no verdict
    label: str  # e.g. "可以加仓", "暂不买入", or "—"
    reasons: list[str]  # deciding reason first


def _band_kind(band: str) -> tuple[VerdictKind, bool]:
    """The band's verdict and whether the label was recognised."""
    if band in BAND_KIND:
        return BAND_KIND[band], True
    if _BELOW.match(band):
        return "add", True
    if _ABOVE.match(band):
        return "trim", True
    m = _BETWEEN.match(band)
    if m and m.group(1) in BAND_KIND and m.group(2) in BAND_KIND:
        a, b = BAND_KIND[m.group(1)], BAND_KIND[m.group(2)]
        return (a if a == b else "hold"), True
    return "hold", False


CAPPED = "只需要基准情景兑现，但红线还不能全部确认，所以先继续持有"


def _band_reason(v: ValuationResult, kind: VerdictKind, capped: bool = False) -> str:
    plain = v.band in BAND_KIND
    where = f"在「{v.band}」" if plain else v.band
    ratio = f"，相当于加权价值的 {v.price / v.weighted:.2f} 倍" if v.weighted and v.weighted > 0 else ""
    tail = "（价格来自估值文件）" if v.price_from_file else ""
    return f"现价 ${v.price:,.2f} {where}{ratio}：{CAPPED if capped else ENDINGS[kind]}。{tail}"


def verdict(
    held: bool,
    valuation: ValuationResult | str | None,
    lines: list[LineResult] | str | None,
    extra: Sequence[str] = (),
) -> Verdict:
    """valuation: the result, the reason the file can't be read (str) or None (no file).
    lines: overheat + thesis-broken results, the red-line file's error (str) or None (no file)."""
    results = lines if isinstance(lines, list) else []
    others = [f"接近红线：{x.text}" for x in results if x.state == "near"]
    others += [f"待复核：{x.text}" for x in results if x.review_due]
    others += list(extra)

    def done(kind: VerdictKind | None, deciding: list[str]) -> Verdict:
        label = NO_VERDICT if kind is None else LABELS[kind][0 if held else 1]
        return Verdict(kind, label, [*deciding, *others])

    hits = [x for x in results if x.state == "hit"]
    if hits:
        return done("trim", [f"红线越过：{x.text}。{x.message}" for x in hits])

    if valuation is None:
        return done(None, ["没有估值文件"])
    if isinstance(valuation, str):
        return done(None, [f"估值文件有误：{valuation}"])
    if valuation.price is None:
        return done(None, ["没有价格"])
    if valuation.band is None:
        return done(None, ["没有价格带"])
    errors = [c.message for c in valuation.checks if c.level == "error"]
    if errors:
        return done(None, [f"估值输入有误：{e}" for e in errors])

    kind, known = _band_kind(valuation.band)
    deciding = [_band_reason(valuation, kind) if known else f"价格带名称无法识别：{valuation.band}"]
    if kind == "add":
        if lines is None:
            cap = ["还没有写红线，无法确认没有越线"]
        elif isinstance(lines, str):
            cap = ["红线文件有误"]
        else:
            cap = [f"无法检查红线：{x.text}" for x in results if x.state == "unknown"]
        if cap:  # the headline says why an "add" band reads 继续持有
            kind, deciding = "hold", [_band_reason(valuation, "add", capped=True), *cap]
    return done(kind, deciding)
