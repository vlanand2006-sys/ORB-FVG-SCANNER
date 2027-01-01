"""Official NSE NIFTY 500 / NIFTY 100 constituent list loader with caching."""

from __future__ import annotations

import csv
import io
import logging
import threading
import time
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,text/plain,*/*",
}


@dataclass(frozen=True)
class UniverseSnapshot:
    nifty500: frozenset[str] = field(default_factory=frozenset)
    nifty100: frozenset[str] = field(default_factory=frozenset)
    company_names: dict[str, str] = field(default_factory=dict)
    fetched_at: float = 0.0
    warning: str | None = None

    @property
    def is_loaded(self) -> bool:
        return len(self.nifty500) > 0


def _parse_nse_csv(text: str) -> tuple[set[str], dict[str, str]]:
    symbols: set[str] = set()
    names: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        sym = (row.get("Symbol") or "").strip().upper()
        name = (row.get("Company Name") or "").strip()
        series = (row.get("Series") or "EQ").strip().upper()
        if not sym or series not in ("EQ", "BE", ""):
            continue
        symbols.add(sym)
        if name:
            names[sym] = name
    return symbols, names


class UniverseProvider:
    def __init__(
        self,
        nifty500_url: str,
        nifty100_url: str,
        cache_seconds: int = 21600,
    ) -> None:
        self.nifty500_url = nifty500_url
        self.nifty100_url = nifty100_url
        self.cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._cache: UniverseSnapshot | None = None

    def get_snapshot(self, force_refresh: bool = False) -> UniverseSnapshot:
        with self._lock:
            now = time.time()
            if (
                not force_refresh
                and self._cache is not None
                and self._cache.is_loaded
                and (now - self._cache.fetched_at) < self.cache_seconds
            ):
                return self._cache

            warnings: list[str] = []
            n500: set[str] = set()
            n100: set[str] = set()
            names: dict[str, str] = {}

            try:
                r500 = requests.get(self.nifty500_url, headers=_HEADERS, timeout=15)
                r500.raise_for_status()
                n500, names500 = _parse_nse_csv(r500.text)
                names.update(names500)
            except Exception as exc:
                logger.warning("Failed to fetch NIFTY 500 CSV: %s", exc)
                warnings.append(f"NIFTY 500 list refresh failed: {exc}")

            try:
                r100 = requests.get(self.nifty100_url, headers=_HEADERS, timeout=15)
                r100.raise_for_status()
                n100, names100 = _parse_nse_csv(r100.text)
                names.update(names100)
            except Exception as exc:
                logger.warning("Failed to fetch NIFTY 100 CSV: %s", exc)
                warnings.append(f"NIFTY 100 list refresh failed: {exc}")

            if n500:
                merged_n100 = n100 if n100 else (set(self._cache.nifty100) if self._cache else set())
                self._cache = UniverseSnapshot(
                    nifty500=frozenset(n500),
                    nifty100=frozenset(merged_n100),
                    company_names=names,
                    fetched_at=now,
                    warning="; ".join(warnings) if warnings else None,
                )
                return self._cache

            if self._cache is not None:
                return UniverseSnapshot(
                    nifty500=self._cache.nifty500,
                    nifty100=self._cache.nifty100,
                    company_names=self._cache.company_names,
                    fetched_at=self._cache.fetched_at,
                    warning="; ".join(warnings) or "Using cached index constituent list",
                )

            return UniverseSnapshot(
                warning="; ".join(warnings) or "Unable to fetch NSE index constituent lists"
            )
