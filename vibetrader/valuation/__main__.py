"""python -m vibetrader.valuation [TICKER] [--price P] [--write] [--file PATH] [--changes] [--read-filing ACC]

Recomputes research/<TICKER>/valuation.yaml against the latest stored close and prints the report, so a
Claude Code session never does the arithmetic itself. No ticker: list the tickers with a valuation file.
Exit code: 0 ok, 1 the result has error checks, 2 the file cannot be used.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from vibetrader.config import Settings
from vibetrader.services import Service
from vibetrader.valuation.briefing import render_briefing
from vibetrader.valuation.params import ValuationError
from vibetrader.valuation.report import render_report


def _price(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"price must be a number > 0, got {text}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m vibetrader.valuation", description=__doc__.split("\n")[2]
    )
    parser.add_argument("ticker", nargs="?", help="e.g. RKLB; omit to list valuation files")
    parser.add_argument("--price", type=_price, help="what-if price instead of the latest stored close")
    parser.add_argument("--write", action="store_true", help="save the report to research/<TICKER>/reports/")
    parser.add_argument(
        "--facts", action="store_true", help="only the latest SEC facts and the reality check"
    )
    parser.add_argument(
        "--file", type=Path, help="recompute another parameter file (a proposal) for this ticker"
    )
    parser.add_argument(
        "--changes",
        action="store_true",
        help="what changed since the file was written (for an update proposal)",
    )
    parser.add_argument(
        "--read-filing",
        metavar="ACCESSION",
        help="save a filing's text to data/filings/ (needs the SEC contact)",
    )
    args = parser.parse_args(argv)
    if args.read_filing and (args.changes or args.write or args.facts or args.price is not None or args.file):
        parser.error("--read-filing stands alone")
    if args.changes and (args.write or args.facts or args.price is not None or args.file is not None):
        parser.error("--changes stands alone: drop --write, --facts, --price and --file")
    if args.file is not None and args.write:
        parser.error("--write saves reports only for the approved file; drop --file")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # reports are Chinese; Windows consoles default to cp1252

    svc = Service(Settings.from_env())
    if not args.ticker:
        print("\n".join(svc.valuation_tickers()))
        return 0
    if args.read_filing:
        if not args.ticker:
            parser.error("--read-filing needs a ticker")
        try:
            path, parts = svc.filing_text(args.ticker, args.read_filing)
        except LookupError as e:
            print(e, file=sys.stderr)
            return 2
        print(path)
        for kind, size in parts:
            print(f"  {kind}: {size:,} characters")
        return 0
    if args.changes:
        try:
            print(render_briefing(svc.changes(args.ticker)), end="")
        except (ValuationError, FileNotFoundError) as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    try:
        view = svc.valuation(args.ticker, args.price, args.file)
    except (ValuationError, FileNotFoundError) as e:
        print(e, file=sys.stderr)
        return 2
    if args.facts:
        if view.facts is None:
            print(
                f"还没有 {view.file.ticker} 的 SEC 财报数据：设置 SEC 联系人后运行 python -m vibetrader.update。"
            )
        else:
            print(view.facts.drop(columns=["链接"]).to_string(index=False))
            print("\n".join(["", *view.reality]))
        return 0
    print(render_report(view.file, view.result, view.raw_facts))
    if args.write:
        print(f"written: {svc.write_report(args.ticker, args.price)}")
    return 1 if any(c.level == "error" for c in view.result.checks) else 0


if __name__ == "__main__":
    sys.exit(main())
