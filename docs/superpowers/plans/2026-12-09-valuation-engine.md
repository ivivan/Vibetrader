# Valuation Engine (Step 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recompute bear/base/bull valuations from a per-stock YAML file against the stored price, with price band, implied expectation, sensitivity, quality checks, a Markdown report, a CLI and a Valuation page. First stock: RKLB.

**Architecture:** New package `vibetrader/valuation/` (pure: `params.py` → `models.py` → `engine.py` → `report.py`, plus `__main__.py` CLI). `Service` loads files from `Settings.research_dir` and the price from the store; valuation tickers join the price update. Page `ui/pages/valuation.py`.

**Tech Stack:** PyYAML (new dependency), pandas, Plotly, Streamlit.

**Spec:** `docs/superpowers/specs/2026-12-09-valuation-engine-design.md`

## Global Constraints

- All arithmetic in Python; report narrative comes from the YAML file, never generated.
- Money in USD; YAML numbers may be plain, scientific (`2.2e9`) or suffixed (`2.2B`, `750M`, `35K`); percentages as decimals (`0.25`) or `25%`.
- `research/` is tracked; `data/` stays private. Tests use `tests/fixtures/`, not `research/`.
- Not a git repo yet: no commit steps.

## Review Focus

1. Price inside a gap between hand-set bands (RKLB: $86–$99) → reported as "between" the two neighbouring bands, not unclassified (Task 3 `test_price_in_band_gap`).
2. No stored price for the ticker → result still renders with the file's price, flagged (Task 4 `test_valuation_falls_back_to_file_price`).
3. Probabilities absent → no weighted value, no error; present but not summing to 100% → error check (Task 3).
4. Negative net debt (net cash) handled by the same formula (Task 2 `test_net_cash_adds_value`).
5. Malformed YAML / missing required input → clear error naming the field (Task 1).

---

### Task 1: Parameter file

**Files:** Create `vibetrader/valuation/__init__.py`, `vibetrader/valuation/params.py`, `tests/fixtures/rklb_2026-09-23.yaml`, `research/RKLB/valuation.yaml`; Modify `pyproject.toml` (add `pyyaml`); Test `tests/test_valuation_params.py`

- `parse_number(v) -> float` (suffixes K/M/B/T, `%`, commas, `$`).
- `@dataclass Param(value: float, kind: str = "assumption", source: str = "", date: date | None = None)`.
- `@dataclass ValuationFile(ticker, as_of: date, model: str, target_year: int | None, price: Param | None, scenarios: dict[str, dict[str, Param]], probabilities: dict[str, float] | None, bands: list[Band], sensitivity: tuple[str, str] | None, watch: list[str], invalidation: list[str], notes: dict[str, str], narratives: dict[str, str])`.
- `@dataclass Band(low: float | None, high: float | None, label: str)`.
- `load_valuation(path) -> ValuationFile`; `ValuationError(message)` naming file + field.

### Task 2: Model formulas

**Files:** Create `vibetrader/valuation/models.py`; Test `tests/test_valuation_models.py`

- `MODELS: dict[str, ModelSpec]` with `required: tuple[str, ...]`, `primary: str`, `multiple: str`, `default_sensitivity: tuple[str, str]`.
- `value_per_share(model, inputs: dict[str, float]) -> float`; `implied(model, base: dict[str, float], price: float) -> dict[str, float]` (closed form).
- B reproduces RKLB 13.6 / 45.71 / 104.24; implied revenue 5.24B and multiple 15.4× at $72.

### Task 3: Engine

**Files:** Create `vibetrader/valuation/engine.py`; Test `tests/test_valuation_engine.py`

`evaluate(vf, price: float, price_date: date | None, today: date) -> ValuationResult` with `scenarios` DataFrame (scenario, value, upside), `weighted`, `band` (label text), `closest`, `implied`, `sensitivity` DataFrame, `checks: list[Check(level: "error"|"warning", message)]`, `price`, `price_date`.

### Task 4: Report, CLI, Service, price update

**Files:** Create `vibetrader/valuation/report.py`, `vibetrader/valuation/__main__.py`; Modify `vibetrader/config.py` (`research_dir`, env `VIBETRADER_RESEARCH_DIR`), `vibetrader/services.py`, `vibetrader/update.py`; Tests `tests/test_valuation_report.py`, `tests/test_services.py`

`render_report(vf, result) -> str` (frontmatter with targets + skill template sections). `Service.valuation_tickers()`, `valuation(ticker) -> (ValuationFile, ValuationResult, changelog: str)`, `write_report(ticker) -> Path`. Valuation tickers are added to price/event updates. CLI prints the scenario table, band, implied expectation, checks; `--write` saves the report.

### Task 5: Valuation page

**Files:** Create `ui/pages/valuation.py`; Modify `ui/streamlit_app.py`, `vibetrader/charts.py`; Tests `tests/test_charts.py`, `tests/test_ui.py`

`charts.valuation_bands_chart(result, bands) -> go.Figure` (price vs bear/base/bull markers and bands on one axis). Page: ticker select, metric row, scenario table, band chart, implied expectation, sensitivity table, checks, watch list / invalidation, change log, "Write report" button.
