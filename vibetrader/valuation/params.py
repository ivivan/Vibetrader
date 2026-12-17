"""Per-stock valuation parameter file (research/<TICKER>/valuation.yaml) → ValuationFile."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import yaml

MODEL_NAMES = ("ev_ebitda", "yield_ebitda", "yield_gross_profit", "ev_sales", "risk_adjusted_revenue")
SCENARIOS = ("bear", "base", "bull")
SCENARIO_LABELS = {"bear": "熊市", "base": "基准", "bull": "牛市"}  # names used in Chinese text
KINDS = ("fact", "guidance", "consensus", "assumption")

_SUFFIX = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
_NUMBER = re.compile(r"^([+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?)\s*([KMBT%]?)$", re.IGNORECASE)


class _Loader(yaml.SafeLoader):
    """SafeLoader with YAML 1.2 booleans: only true/false, so tickers like ON or YES stay strings."""


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


class ValuationError(ValueError):
    """A parameter file that cannot be used; the message names the file and field."""


def parse_number(raw: object) -> float:
    """6, 72.5, "2.2B", "750M", "2.2e9", "25%" (→ 0.25), "$1,234.5" → float. Anything else → ValueError."""
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"not a number: {raw!r}")
    if isinstance(raw, int | float):
        return float(raw)
    if not isinstance(raw, str):
        raise ValueError(f"not a number: {raw!r}")  # noqa: TRY004 - callers catch ValueError
    m = _NUMBER.match(raw.strip().replace("$", "").replace(",", ""))
    if not m:
        raise ValueError(f"not a number: {raw!r}")
    value, suffix = float(m.group(1)), m.group(2).upper()
    if suffix == "%":
        return value / 100
    return value * _SUFFIX.get(suffix, 1.0)


@dataclass(frozen=True)
class Param:
    value: float
    kind: str = "assumption"
    source: str = ""
    date: date | None = None


@dataclass(frozen=True)
class Band:
    low: float | None
    high: float | None
    label: str


@dataclass(frozen=True)
class TreeStep:
    """One event of a probability tree: what must happen, and its probability (0–1)."""

    event: str
    p: float


TREE_KEYS = ("avoid_bear", "bull_if")


@dataclass
class ValuationFile:
    ticker: str
    as_of: date
    model: str
    target_year: int | None
    price: Param | None
    scenarios: dict[str, dict[str, Param]]
    probabilities: dict[str, float] | None = None
    # (avoid_bear, bull_if): bear = 1 − p1, bull = p1 × p2, base = the rest (engine computes)
    probability_tree: tuple[TreeStep, TreeStep] | None = None
    bands: list[Band] = field(default_factory=list)
    sensitivity: tuple[str, str] | None = None
    watch: list[str] = field(default_factory=list)
    invalidation: list[str] = field(default_factory=list)
    notes: dict[str, str] = field(default_factory=dict)
    narratives: dict[str, str] = field(default_factory=dict)

    def inputs(self, scenario: str) -> dict[str, float]:
        return {name: p.value for name, p in self.scenarios[scenario].items()}


class _Reader:
    def __init__(self, path: Path):
        self.path = path

    def fail(self, where: str, problem: str) -> ValuationError:
        return ValuationError(f"{self.path}: {where}: {problem}")

    def number(self, raw: object, where: str) -> float:
        try:
            return parse_number(raw)
        except ValueError as e:
            raise self.fail(where, str(e)) from None

    def day(self, raw: object, where: str) -> date:
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            raise self.fail(where, f"not a date (YYYY-MM-DD): {raw!r}") from None

    def param(self, raw: object, where: str) -> Param:
        if not isinstance(raw, dict):
            return Param(self.number(raw, where))
        if "value" not in raw:
            raise self.fail(where, "needs a value")
        kind = str(raw.get("kind", "assumption"))
        if kind not in KINDS:
            raise self.fail(f"{where}.kind", f"must be one of {', '.join(KINDS)}")
        when = raw.get("date")
        return Param(
            self.number(raw["value"], where),
            kind,
            str(raw.get("source", "") or ""),
            self.day(when, f"{where}.date") if when is not None else None,
        )

    def strings(self, raw: object, where: str) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise self.fail(where, "must be a list")
        return [str(x) for x in raw]

    def text_map(self, raw: object, where: str) -> dict[str, str]:
        if raw is None:
            return {}
        if not isinstance(raw, dict):
            raise self.fail(where, "must be a mapping")
        return {str(k): str(v) for k, v in raw.items()}


def load_valuation(path: Path) -> ValuationFile:
    path = Path(path)
    if not path.exists():
        raise ValuationError(f"{path}: not found")
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        raise ValuationError(f"{path}: not valid YAML ({e})") from None
    r = _Reader(path)
    if not isinstance(doc, dict):
        raise r.fail("file", "must be a mapping of fields")

    for required in ("ticker", "as_of", "model", "scenarios"):
        if doc.get(required) in (None, ""):
            raise r.fail(required, "missing")
    model = str(doc["model"])
    if model not in MODEL_NAMES:
        raise r.fail("model", f"must be one of {', '.join(MODEL_NAMES)}")

    raw_scenarios = doc["scenarios"]
    if not isinstance(raw_scenarios, dict):
        raise r.fail("scenarios", "must be a mapping of bear/base/bull")
    scenarios: dict[str, dict[str, Param]] = {}
    for name in SCENARIOS:
        inputs = raw_scenarios.get(name)
        if not isinstance(inputs, dict):
            raise r.fail(f"scenarios.{name}", "missing (bear, base and bull are all required)")
        scenarios[name] = {str(k): r.param(v, f"scenarios.{name}.{k}") for k, v in inputs.items()}

    probabilities = None
    if doc.get("probabilities") is not None:
        raw_p = doc["probabilities"]
        if not isinstance(raw_p, dict):
            raise r.fail("probabilities", "must map bear/base/bull to a share")
        probabilities = {str(k): r.number(v, f"probabilities.{k}") for k, v in raw_p.items()}

    probability_tree = None
    if doc.get("probability_tree") is not None:
        raw_t = doc["probability_tree"]
        if not isinstance(raw_t, dict):
            raise r.fail("probability_tree", "must give avoid_bear and bull_if, each {event, p}")
        steps = []
        for key in TREE_KEYS:
            step = raw_t.get(key)
            where = f"probability_tree.{key}"
            if not isinstance(step, dict):
                raise r.fail(where, "missing: needs {event, p}")
            if not str(step.get("event") or "").strip():
                raise r.fail(f"{where}.event", "missing: what must happen, in words")
            if step.get("p") is None:
                raise r.fail(f"{where}.p", "missing: its probability, e.g. 70%")
            steps.append(TreeStep(str(step["event"]).strip(), r.number(step["p"], f"{where}.p")))
        probability_tree = (steps[0], steps[1])

    bands = []
    for i, b in enumerate(doc.get("bands") or []):
        where = f"bands[{i}]"
        if not isinstance(b, dict):
            raise r.fail(where, "must be {low, high, label}")
        if not b.get("label"):
            raise r.fail(f"{where}.label", "missing")
        low = r.number(b["low"], f"{where}.low") if b.get("low") is not None else None
        high = r.number(b["high"], f"{where}.high") if b.get("high") is not None else None
        if low is None and high is None:
            raise r.fail(where, "needs low, high or both")
        bands.append(Band(low, high, str(b["label"])))

    sensitivity = None
    if doc.get("sensitivity") is not None:
        s = doc["sensitivity"]
        if not (isinstance(s, list) and len(s) == 2):
            raise r.fail("sensitivity", "must be two input names, e.g. [revenue, ev_sales]")
        sensitivity = (str(s[0]), str(s[1]))

    target_year = doc.get("target_year")
    price = doc.get("price")
    return ValuationFile(
        ticker=str(doc["ticker"]).strip().upper(),
        as_of=r.day(doc["as_of"], "as_of"),
        model=model,
        target_year=int(r.number(target_year, "target_year")) if target_year is not None else None,
        price=r.param(price, "price") if price is not None else None,
        scenarios=scenarios,
        probabilities=probabilities,
        probability_tree=probability_tree,
        bands=bands,
        sensitivity=sensitivity,
        watch=r.strings(doc.get("watch"), "watch"),
        invalidation=r.strings(doc.get("invalidation"), "invalidation"),
        notes=r.text_map(doc.get("notes"), "notes"),
        narratives=r.text_map(doc.get("narratives"), "narratives"),
    )


def valuation_path(research_dir: Path, ticker: str) -> Path:
    return Path(research_dir) / ticker.upper() / "valuation.yaml"


def list_tickers(research_dir: Path | None) -> list[str]:
    """Tickers with a research/<TICKER>/valuation.yaml, sorted."""
    if research_dir is None or not Path(research_dir).is_dir():
        return []
    return sorted(d.name.upper() for d in Path(research_dir).iterdir() if (d / "valuation.yaml").is_file())
