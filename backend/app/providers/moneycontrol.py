"""Moneycontrol Volume Shockers stock discovery provider.

Uses only the legitimately accessible public SSR page:
https://www.moneycontrol.com/stocks/market-stats/volume-shockers-nse/
Parses `__NEXT_DATA__` JSON (primary) or HTML table rows (fallback).
Does not bypass access controls, rate limits, or authentication.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

import requests
from bs4 import BeautifulSoup

from app.time_utils import now_ist

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


@dataclass(frozen=True)
class DiscoveredStock:
    rank: int
    symbol: str
    yahoo_symbol: str
    company_name: str
    price: float | None
    pct_change: float | None
    volume: float | None
    volume_multiple: float | None
    avg_volume: float | None
    source_timestamp: str | None = None
    source_exchange: str = "NSE"
    source_index: str | None = None


@dataclass(frozen=True)
class DiscoveryResult:
    stocks: list[DiscoveredStock] = field(default_factory=list)
    fetched_at: datetime | None = None
    source_url: str = ""
    index_name: str | None = None
    raw_count: int = 0
    warning: str | None = None
    error: str | None = None


def parse_number(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text in ("-", "--", "N/A", "NA", "null", "None"):
        return None
    cleaned = text.replace(",", "").replace("%", "").replace("₹", "").replace("x", "").replace("X", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _normalize_symbol(raw: object) -> str | None:
    if not raw:
        return None
    sym = str(raw).strip().upper()
    if sym.endswith(".NS") or sym.endswith(".BO"):
        sym = sym[:-3]
    sym = re.sub(r"\s+", "", sym)
    if not sym or not re.match(r"^[A-Z0-9&\-_]{1,24}$", sym):
        return None
    return sym


def to_yahoo_symbol(symbol: str) -> str:
    clean = symbol.strip().upper()
    if clean.endswith(".NS") or clean.endswith(".BO"):
        return clean
    return f"{clean}.NS"


def parse_moneycontrol_html(html: str, source_url: str = "") -> DiscoveryResult:
    """Parse Moneycontrol Volume Shockers SSR HTML into ranked DiscoveredStock records."""
    fetched_at = now_ist()

    # Primary: __NEXT_DATA__ JSON payload
    nd_match = _NEXT_DATA_RE.search(html)
    if nd_match:
        try:
            payload = json.loads(nd_match.group(1))
            msd = (
                payload.get("props", {})
                .get("pageProps", {})
                .get("marketStatsData", {})
            )
            overview = msd.get("marketStatsOverviewData", {}) or {}
            items = overview.get("list") or []
            selected_idx = msd.get("selectedIndices") or {}
            index_name = selected_idx.get("name")
            if isinstance(items, list) and items:
                seen: set[str] = set()
                stocks: list[DiscoveredStock] = []
                for idx, item in enumerate(items, start=1):
                    if not isinstance(item, dict):
                        continue
                    ex = str(item.get("exchange") or item.get("ex") or "NSE").upper()
                    if ex in ("B", "BSE"):
                        continue
                    sym = _normalize_symbol(item.get("symbol"))
                    if not sym or sym in seen:
                        continue
                    seen.add(sym)
                    price = parse_number(item.get("currentPrice"))
                    pct = parse_number(item.get("currPerChange") if item.get("currPerChange") is not None else item.get("perChange"))
                    vol = parse_number(item.get("volume"))
                    vol_mult = parse_number(item.get("volMultiplier"))
                    avg_vol = parse_number(item.get("avgVol"))
                    company_name = str(item.get("stockName") or sym).strip()
                    dttime = str(item.get("dttime") or "").strip() or None
                    stocks.append(
                        DiscoveredStock(
                            rank=idx,
                            symbol=sym,
                            yahoo_symbol=to_yahoo_symbol(sym),
                            company_name=company_name,
                            price=price,
                            pct_change=pct,
                            volume=vol,
                            volume_multiple=vol_mult,
                            avg_volume=avg_vol,
                            source_timestamp=dttime,
                            source_exchange="NSE",
                            source_index=str(index_name) if index_name else None,
                        )
                    )
                warning = None
                if len(stocks) < 100:
                    warning = (
                        f"Moneycontrol public Volume Shockers page legitimately returned {len(stocks)} "
                        f"ranked records in this snapshot; cumulative intraday watchlist retains earlier discoveries."
                    )
                return DiscoveryResult(
                    stocks=stocks,
                    fetched_at=fetched_at,
                    source_url=source_url,
                    index_name=str(index_name) if index_name else None,
                    raw_count=len(items),
                    warning=warning,
                )
        except Exception as exc:
            logger.warning("Failed parsing Moneycontrol __NEXT_DATA__: %s; trying HTML table fallback", exc)

    # Fallback: parse HTML tables directly
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not headers:
            continue
        rows = table.find_all("tr")
        seen = set()
        stocks = []
        rank = 0
        for tr in rows[1:]:
            cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cells) < 4:
                continue
            raw_name = cells[0].strip()
            if not raw_name:
                continue
            sym = _normalize_symbol(raw_name.split()[0])
            if not sym or sym in seen:
                continue
            seen.add(sym)
            rank += 1
            price = parse_number(cells[1]) if len(cells) > 1 else None
            vol = parse_number(cells[4]) if len(cells) > 4 else None
            stocks.append(
                DiscoveredStock(
                    rank=rank,
                    symbol=sym,
                    yahoo_symbol=to_yahoo_symbol(sym),
                    company_name=raw_name,
                    price=price,
                    pct_change=None,
                    volume=vol,
                    volume_multiple=None,
                    avg_volume=None,
                    source_exchange="NSE",
                )
            )
        if stocks:
            return DiscoveryResult(
                stocks=stocks,
                fetched_at=fetched_at,
                source_url=source_url,
                raw_count=len(stocks),
                warning="Parsed Moneycontrol via HTML table fallback; some fields (symbol/%/multiple) may be limited.",
            )

    return DiscoveryResult(
        stocks=[],
        fetched_at=fetched_at,
        source_url=source_url,
        error="Moneycontrol Volume Shockers response did not contain recognizable stock rows.",
    )


class MoneycontrolProvider:
    def __init__(self, url: str, cache_seconds: int = 180) -> None:
        self.url = url
        self.cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._cached: DiscoveryResult | None = None
        self._cached_epoch: float = 0.0

    def fetch_volume_shockers(self, force_refresh: bool = False) -> DiscoveryResult:
        with self._lock:
            now = time.time()
            if (
                not force_refresh
                and self._cached is not None
                and self._cached.stocks
                and (now - self._cached_epoch) < self.cache_seconds
            ):
                return self._cached

            try:
                resp = requests.get(self.url, headers=_HEADERS, timeout=20)
                if resp.status_code in (403, 429, 503):
                    msg = (
                        f"Moneycontrol returned HTTP {resp.status_code} (access restricted or temporarily unavailable). "
                        f"Not bypassing restriction."
                    )
                    logger.warning(msg)
                    if self._cached is not None:
                        return DiscoveryResult(
                            stocks=self._cached.stocks,
                            fetched_at=self._cached.fetched_at,
                            source_url=self.url,
                            index_name=self._cached.index_name,
                            raw_count=self._cached.raw_count,
                            warning=msg + " Serving last cached snapshot.",
                        )
                    return DiscoveryResult(source_url=self.url, fetched_at=now_ist(), error=msg)
                resp.raise_for_status()
                parsed = parse_moneycontrol_html(resp.text, source_url=self.url)
                if parsed.stocks:
                    self._cached = parsed
                    self._cached_epoch = now
                    return parsed
                if self._cached is not None:
                    return DiscoveryResult(
                        stocks=self._cached.stocks,
                        fetched_at=self._cached.fetched_at,
                        source_url=self.url,
                        index_name=self._cached.index_name,
                        raw_count=self._cached.raw_count,
                        warning=(parsed.error or "Empty Moneycontrol response") + " — serving last cached snapshot.",
                    )
                return parsed
            except Exception as exc:
                logger.warning("Moneycontrol discovery failed: %s", exc)
                if self._cached is not None:
                    return DiscoveryResult(
                        stocks=self._cached.stocks,
                        fetched_at=self._cached.fetched_at,
                        source_url=self.url,
                        index_name=self._cached.index_name,
                        raw_count=self._cached.raw_count,
                        warning=f"Moneycontrol fetch failed ({exc}); serving last cached snapshot.",
                    )
                return DiscoveryResult(
                    source_url=self.url,
                    fetched_at=now_ist(),
                    error=f"Moneycontrol fetch failed: {exc}",
                )
