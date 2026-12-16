from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

BENCHMARKS = ("SPY", "QQQ")
# Market context for valuation updates: fetched like the benchmarks, never shown as holdings or watchlist rows.
MARKET_SERIES = {"^TNX": "10年期美债收益率", "^IRX": "3个月美债收益率", "^VIX": "VIX 波动率指数"}
YIELD_SERIES = ("^TNX", "^IRX")  # quoted in percent: changes are shown in percentage points
HISTORY_DAYS = 400  # minimum history per ticker: 200-day average + 52-week range


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    research_dir: Path | None = None  # research/<TICKER>/valuation.yaml; None: no valuations

    @property
    def trades_path(self) -> Path:
        return self.data_dir / "trades.csv"

    @property
    def holdings_path(self) -> Path:
        return self.data_dir / "holdings.csv"

    @property
    def watchlist_path(self) -> Path:
        return self.data_dir / "watchlist.csv"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "settings.toml"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "market.db"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            Path(os.environ.get("VIBETRADER_DATA_DIR", "data")),
            Path(os.environ.get("VIBETRADER_RESEARCH_DIR", "research")),
        )


def _read_settings(path: Path) -> tuple[dict, str | None]:
    """(settings, problem). A missing or malformed file never raises: the pages must still load."""
    if not path.exists():
        return {}, f"{path} not found"
    try:
        with open(path, "rb") as f:
            return tomllib.load(f), None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as e:
        return {}, f'{path} is not valid TOML ({e}). Text values need quotes: contact = "Name email"'


def load_user_settings(path: Path) -> dict:
    """The owner's local settings (data/settings.toml, git-ignored). Missing or malformed file → {}."""
    return _read_settings(path)[0]


def _contact(settings: dict) -> tuple[str | None, str | None]:
    sec = settings.get("sec") if isinstance(settings, dict) else None
    raw = sec.get("contact") if isinstance(sec, dict) else None
    value = raw.strip() if isinstance(raw, str) else ""
    if not value:
        return None, 'no [sec] contact set: add  contact = "Name email"'
    if "example.com" in value:
        return None, "[sec] contact is still the example placeholder"
    if not value.isascii():
        # HTTP headers must be Latin-1; SEC asks for a plain name + email anyway
        return None, "[sec] contact must use English letters only (e.g. a pinyin name and your email)"
    return value, None


def sec_contact(settings: dict) -> str | None:
    """Contact for SEC's required User-Agent, or None when not usable."""
    return _contact(settings)[0]


def sec_setup_problem(path: Path) -> str | None:
    """Why SEC filings are off, in plain words; None when the contact is usable."""
    settings, problem = _read_settings(path)
    return problem or _contact(settings)[1]
