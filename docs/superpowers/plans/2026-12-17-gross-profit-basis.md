# 毛利倍数估值与“倍数失效”警告 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Warn when a scenario's enterprise value is ≤ 0, and add a `yield_gross_profit` model (gross profit × multiple; operating costs only as an EBITDA reference).

**Architecture:** One more `ModelSpec` in `valuation/models.py`; per-scenario checks in `engine.evaluate`; labels/EBITDA line in `report.py`; multiple name in `flip.py`.

**Tech Stack:** Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-gross-profit-basis-design.md`

## Global Constraints

- Every check / report sentence is Chinese (`test_check_messages_are_chinese_sentences`).
- No new settings or required inputs; `yield_ebitda` unchanged.
- Tests never hit the network.

## Review Focus

- A scenario with missing inputs (value NaN) must not raise or emit the EV warning.
- `operating_costs` absent in `yield_gross_profit` → no EBITDA line, no EBITDA warning.
- Implied expectation and sensitivity work for the new model (inputs enter linearly).
- Flip test moves `ev_gross_profit` ±20%.
- Old `yield_ebitda` files (CRCL) render exactly as before apart from the new warning when EV ≤ 0.

---

### Task 1: EV ≤ 0 warning (all models)

**Files:** Modify `vibetrader/valuation/engine.py`; Test `tests/test_valuation_engine.py`

- [ ] Test `test_negative_enterprise_value_warns`: a `yield_ebitda` file whose bear EBITDA < 0 → a warning containing “熊市” and “企业价值为负”; base/bull with positive EV → no such warning for them.
- [ ] Run, watch fail. Implement in `evaluate`: for each finite scenario value, `ev = value × diluted_shares + net_debt`; `ev <= 0` → `Check("warning", f"{zh}：企业价值为负或为零，倍数在这里没有意义；这个情景的价值只剩净现金")`.
- [ ] Run engine tests incl. the Chinese-sentence test. Commit.

### Task 2: `yield_gross_profit` model

**Files:** Modify `vibetrader/valuation/models.py`, `params.py` (`MODEL_NAMES`), `engine.py` (`MULTIPLES` if listed there), `report.py` (labels, `_MULTIPLE`), `flip.py` (`MULTIPLE_INPUTS`); Tests `tests/test_valuation_models.py`, `tests/test_valuation_engine.py`, `tests/test_valuation_report.py`, `tests/test_flip.py`

- [ ] Tests: value = ((balance×yield×(1−payout)+other)×ev_gross_profit − net_debt)/shares; `implied` solves `["balance","yield_rate","ev_gross_profit"]`; default sensitivity `("balance","yield_rate")`; loader accepts the model; label 毛利倍数 renders `12.0×`; flip shifts `ev_gross_profit`; engine warns “按假设会亏损” when gross profit − operating_costs ≤ 0 and says nothing when `operating_costs` is absent; report shows one EBITDA reference line (熊市/基准/牛市) only when `operating_costs` is present.
- [ ] Watch fail; implement; run the valuation and flip tests; commit.

### Task 3: Docs

- [ ] CLAUDE.md valuation paragraph: model D′ `yield_gross_profit` and the EV ≤ 0 warning. Skill model menu: when to use it; method rule “有全年指引时倒推剩余季度”。 Full suite + ruff. Commit.
