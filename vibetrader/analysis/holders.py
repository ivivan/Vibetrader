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


def _family(name: str) -> str:
    """A fund family's first word: "The Vanguard Group" and "Vanguard Capital Management LLC" → "VANGUARD"."""
    words = normalize_name(name).split()
    if words and words[0] == "THE":
        words = words[1:]
    return words[0] if words else ""


def _handed_over(f: HolderFiling, filings: list[HolderFiling], related: list[str]) -> bool:
    """An exit that only moved the stake to an affiliate (e.g. Vanguard's 2026 split into two filers)."""
    own, fam = normalize_name(f.filer), _family(f.filer)
    if not fam:
        return False
    when = f.event_date or f.filed
    for g in filings:
        if (
            g.parsed
            and _family(g.filer) == fam
            and normalize_name(g.filer) != own
            and g.percent is not None
            and g.percent >= FIVE
            and (g.event_date or g.filed) >= when
        ):
            return True
    return any(_family(n) == fam and normalize_name(n) != own for n in related)


def holder_rows(filings: list[HolderFiling], related: list[str] | tuple[str, ...] = ()) -> list[HolderRow]:
    """Each filing compared with the previous readable filing of the same holder; newest first out.

    `related`: other holder names known to hold the stock (Yahoo's top 10), used to spot hand-overs to affiliates.
    """
    last: dict[str, HolderFiling] = {}
    out = []
    for f in sorted(filings, key=lambda f: (f.event_date or f.filed, f.filed, f.accession)):
        key = normalize_name(f.filer)
        row = _row(f, last.get(key) if f.parsed else None)
        if row.event == "below5" and _handed_over(f, filings, list(related)):
            row = HolderRow(f, row.previous, None, "转由关联机构申报")
        out.append(row)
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
