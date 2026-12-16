"""Load research/<TICKER>/redlines.yaml (design: docs/superpowers/specs/2026-12-16-redlines-design.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import yaml

from vibetrader.valuation.params import SCENARIOS, _Loader, parse_number

REQUIRED = object()
# check type → field → (kind, default or REQUIRED); kind is float, int or "scenario"
CHECK_TYPES: dict[str, dict[str, tuple[object, object]]] = {
    "price_above_value": {"scenario": ("scenario", REQUIRED)},
    "hot_momentum": {"rsi": (float, REQUIRED), "above_ma200": (float, REQUIRED)},
    "share_growth": {"max": (float, REQUIRED)},
    "revenue_growth": {"min": (float, REQUIRED), "quarters": (int, 2)},
    "cash_runway": {"min_years": (float, REQUIRED)},
    "insider_selling": {"min_usd": (float, REQUIRED), "days": (int, 90)},
}
STATES = ("ok", "near", "hit")


class RedLinesError(ValueError):
    """An unusable red-lines file; the message names the file, the line and the field."""


@dataclass(frozen=True)
class LineStatus:
    state: Literal["ok", "near", "hit"]
    checked: date
    note: str


@dataclass(frozen=True)
class RedLine:
    text: str
    check_type: str | None  # None: a written line, checked by Claude
    fields: dict[str, float | int | str] = field(default_factory=dict)
    status: LineStatus | None = None  # written lines only; None = not checked yet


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


class _Reader:
    def __init__(self, path: Path):
        self.path = path

    def fail(self, where: str, problem: str) -> RedLinesError:
        return RedLinesError(f"{self.path}: {where}: {problem}")

    def day(self, raw: object, where: str) -> date:
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            raise self.fail(where, f"not a date (YYYY-MM-DD): {raw!r}") from None

    def value(self, kind: object, raw: object, where: str) -> float | int | str:
        if kind == "scenario":
            if str(raw) not in SCENARIOS:
                raise self.fail(where, f"must be one of {', '.join(SCENARIOS)}")
            return str(raw)
        try:
            number = parse_number(raw)
        except ValueError as e:
            raise self.fail(where, str(e)) from None
        if kind is int:
            if number != int(number) or number <= 0:
                raise self.fail(where, f"must be a whole number above 0: {raw!r}")
            return int(number)
        return number

    def check(self, raw: object, where: str) -> tuple[str, dict]:
        if not isinstance(raw, dict):
            raise self.fail(where, "must be a mapping with a type")
        kind = str(raw.get("type", ""))
        if kind not in CHECK_TYPES:
            raise self.fail(f"{where}.type", f"must be one of {', '.join(CHECK_TYPES)}")
        spec = CHECK_TYPES[kind]
        extra = set(raw) - set(spec) - {"type"}
        if extra:
            raise self.fail(f"{where}.{min(extra)}", f"not a field of {kind}")
        fields = {}
        for name, (vkind, default) in spec.items():
            if name not in raw or raw[name] is None:
                if default is REQUIRED:
                    raise self.fail(f"{where}.{name}", "missing")
                fields[name] = default
            else:
                fields[name] = self.value(vkind, raw[name], f"{where}.{name}")
        return kind, fields

    def status(self, raw: object, where: str) -> LineStatus:
        if not isinstance(raw, dict):
            raise self.fail(where, "must be a mapping of state, checked, note")
        state = str(raw.get("state", ""))
        if state not in STATES:
            raise self.fail(f"{where}.state", f"must be one of {', '.join(STATES)}")
        if raw.get("checked") is None:
            raise self.fail(f"{where}.checked", "missing")
        return LineStatus(state, self.day(raw["checked"], f"{where}.checked"), str(raw.get("note") or ""))  # type: ignore[arg-type]

    def lines(self, raw: object, where: str) -> list[RedLine]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise self.fail(where, "must be a list")
        out = []
        for i, item in enumerate(raw):
            at = f"{where}[{i}]"
            if not isinstance(item, dict):
                raise self.fail(at, "must be a mapping with text")
            text = str(item.get("text") or "").strip()
            if not text:
                raise self.fail(f"{at}.text", "missing")
            if item.get("check") is not None and item.get("status") is not None:
                raise self.fail(at, "has both check and status; an automatic line has no status")
            if item.get("check") is not None:
                kind, fields = self.check(item["check"], f"{at}.check")
                out.append(RedLine(text, kind, fields))
            else:
                status = (
                    self.status(item["status"], f"{at}.status") if item.get("status") is not None else None
                )
                out.append(RedLine(text, None, {}, status))
        return out

    def strings(self, raw: object, where: str) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise self.fail(where, "must be a list")
        return [str(x) for x in raw]


def load_redlines(path: Path) -> RedLinesFile:
    path = Path(path)
    if not path.exists():
        raise RedLinesError(f"{path}: not found")
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)  # _Loader is a SafeLoader
    except yaml.YAMLError as e:
        raise RedLinesError(f"{path}: not valid YAML ({e})") from None
    r = _Reader(path)
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise r.fail("file", "must be a mapping of fields")
    return RedLinesFile(
        ticker=str(doc.get("ticker") or path.parent.name).strip().upper(),
        buy_reason=str(doc.get("buy_reason") or "").strip(),
        overheat=r.lines(doc.get("overheat"), "overheat"),
        thesis_broken=r.lines(doc.get("thesis_broken"), "thesis_broken"),
        watch=r.strings(doc.get("watch"), "watch"),
    )
