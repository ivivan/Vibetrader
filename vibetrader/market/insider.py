"""SEC Form 4 (insider transactions): raw XML → InsiderTrade rows. Network access lives in events.SecFilings."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # SEC EDGAR is the only source; expat limits entity expansion
from datetime import date

from vibetrader.models import InsiderTrade

_STYLESHEET = re.compile(r"/xslF345X\d\d/")


def raw_form4_url(url: str) -> str:
    """EDGAR's filing index points at an HTML rendering (…/xslF345X06/x.xml); the raw XML is the same path without it."""
    return _STYLESHEET.sub("/", url)


def _text(node: ET.Element | None, path: str) -> str:
    found = node.find(path) if node is not None else None
    return (found.text or "").strip() if found is not None else ""


def _number(node: ET.Element, path: str) -> float | None:
    raw = _text(node, path)
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def _role(owner: ET.Element | None) -> str:
    rel = owner.find("reportingOwnerRelationship") if owner is not None else None
    if rel is None:
        return ""
    title = _text(rel, "officerTitle")
    if title:
        return title
    flags = {
        "isDirector": "Director",
        "isOfficer": "Officer",
        "isTenPercentOwner": "10% owner",
        "isOther": "Other",
    }
    return ", ".join(name for tag, name in flags.items() if _text(rel, tag) in ("1", "true"))


def parse_form4(ticker: str, accession: str, filed: date, xml: str) -> list[InsiderTrade]:
    """Non-derivative transactions of one Form 4; [] when the issuer is another company."""
    root = ET.fromstring(xml.strip().encode("utf-8"))  # see the import note
    if _text(root, "issuer/issuerTradingSymbol").upper() != ticker.upper():
        return []
    plan = _text(root, "aff10b5One")
    planned = None if not plan else plan in ("1", "true")
    owners = root.findall("reportingOwner")
    owner = owners[0] if owners else None
    name = "、".join(n for n in (_text(o, "reportingOwnerId/rptOwnerName") for o in owners) if n)
    role = _role(owner)  # the first owner's role: a joint filing's lead filer
    out = []
    for i, tx in enumerate(root.findall("nonDerivativeTable/nonDerivativeTransaction")):
        day = _text(tx, "transactionDate/value")[:10]
        shares = _number(tx, "transactionAmounts/transactionShares/value")
        if not day or shares is None:
            continue
        out.append(
            InsiderTrade(
                ticker.upper(),
                accession,
                i,
                filed,
                date.fromisoformat(day),
                name,
                role,
                _text(tx, "transactionCoding/transactionCode"),
                shares,
                _number(tx, "transactionAmounts/transactionPricePerShare/value"),
                planned,
            )
        )
    return out
