"""Big-holder events from 13D/13G filings: fixed rules, reference only (never a valuation, red line or 建议)."""

from __future__ import annotations

from vibetrader.market.holders import normalize_name
from vibetrader.models import HolderAlert, HolderFiling, HolderRow

BIG_CUT_POINTS = 1.0  # percentage points lower than the same holder's previous filing
FIVE = 5.0


def _is_13d(form: str) -> bool:
    return "13D" in form


def _pct(p: float) -> str:
    return f"{p:g}%"


def _row(f: HolderFiling, prev: HolderFiling | None) -> HolderRow:
    if not f.parsed:
        return HolderRow(f, None, None, "无法读取")
    before = prev.percent if prev is not None else None
    amended = f.form.endswith("/A")
    if f.percent is not None and f.percent < FIVE and amended:
        return HolderRow(f, before, "below5", "降到 5% 以下")
    if _is_13d(f.form) and (not amended or (prev is not None and not _is_13d(prev.form))):
        return HolderRow(f, before, "activist", "激进投资者（13D）")
    if prev is None:
        return HolderRow(f, None, None, "首次申报" if f.percent is not None else "—")
    if f.percent is None or before is None:
        return HolderRow(f, before, None, "—")
    change = f"{_pct(before)} → {_pct(f.percent)}"
    if before - f.percent >= BIG_CUT_POINTS and f.percent >= FIVE:
        return HolderRow(f, before, "cut", change)
    return HolderRow(f, before, None, change)


def holder_rows(filings: list[HolderFiling]) -> list[HolderRow]:
    """Each filing compared with the previous readable filing of the same holder (oldest-first input); newest first out."""
    last: dict[str, HolderFiling] = {}
    out = []
    for f in sorted(filings, key=lambda f: (f.event_date or f.filed, f.filed, f.accession)):
        key = normalize_name(f.filer)
        out.append(_row(f, last.get(key) if f.parsed else None))
        if f.parsed and key:
            last[key] = f
    return out[::-1]


def holder_alerts(rows: list[HolderRow]) -> tuple[HolderAlert, ...]:
    out = []
    for r in rows:
        f = r.filing
        if r.event == "below5":
            when = f"，事件日 {f.event_date.isoformat()}" if f.event_date else ""
            text = f"机构减持：{f.filer} 降到 {_pct(f.percent)}（5% 以下{when}）"
        elif r.event == "cut":
            text = f"机构减持：{f.filer} {r.change}"
        elif r.event == "activist":
            held = f" 持股 {_pct(f.percent)}" if f.percent is not None else ""
            text = f"激进投资者：{f.filer}{held}（13D）"
        else:
            continue
        out.append(HolderAlert(f.accession, text, f.filed))
    return tuple(out)
