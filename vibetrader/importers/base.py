"""Importer interface. Broker-specific CSV importers (Schwab, IBKR, ...) will implement this later."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from vibetrader.models import Trade


class BrokerImporter(Protocol):
    name: str

    def read(self, path: Path) -> list[Trade]: ...
