"""Yahoo Finance intraday OHLCV provider with batching, caching, and stale checks.

Note: Yahoo Finance data is NOT guaranteed real-time. This provider surfaces
freshness metadata and stale-data warnings, rejects incomplete candles, and
never fabricates missing OHLCV rows.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd
import yfinance as yf

from app.strategy.engine import normalize_ohlcv
from app.time_utils import IST, ensure_ist, is_candle_completed, now_ist

logger = logging.getLogger(__name__)

# Fetch extra lookback days so ta.sma(volume, 20)[2] is populated before 09:30 IST.
_PERIOD_BY_TIMEFRAME: dict[str, str] = {
    "1m": "2d",
    "5m": "5d",
    "15m": "5d",
}


@dataclass
class CandleBatchResult:
    data: dict[str, pd.DataFrame] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    fetched_at: datetime = field(default_factory=now_ist)
    cache_hit_count: int = 0
    warning: str | None = None


def filter_completed_candles(
    df: pd.DataFrame,
    timeframe: str,
    reference_now: datetime | None = None,
) -> pd.DataFrame:
    """Drop any forming candle whose closing timestamp is still in the future."""
    norm = normalize_ohlcv(df)
    if norm.empty:
        return norm
    ref = ensure_ist(reference_now or now_ist())
    mask = [is_candle_completed(ts.to_pydatetime(), timeframe, reference_now=ref) for ts in norm["timestamp"]]
    return norm.loc[mask].reset_index(drop=True)


def sanitize_yahoo_frame(raw_df: pd.DataFrame, timeframe: str, reference_now: datetime | None = None) -> pd.DataFrame:
    """Normalize a yfinance frame, drop rows with completely invalid OHLC, and keep completed candles only."""
    if raw_df is None or raw_df.empty:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    norm = normalize_ohlcv(raw_df)
    # Require valid positive OHLC prices; keep rows with NaN/0 volume so strategy engine can explicitly reject invalid volume.
    valid_ohlc = (
        norm["open"].notna()
        & norm["high"].notna()
        & norm["low"].notna()
        & norm["close"].notna()
        & (norm["open"] > 0)
        & (norm["high"] > 0)
        & (norm["low"] > 0)
        & (norm["close"] > 0)
    )
    cleaned = norm.loc[valid_ohlc].copy()
    # Negative volume is invalid; convert to NaN so the engine rejects it rather than corrupting SMA.
    cleaned.loc[cleaned["volume"] < 0, "volume"] = float("nan")
    return filter_completed_candles(cleaned, timeframe=timeframe, reference_now=reference_now)


def _extract_ticker_df(downloaded: pd.DataFrame, ticker: str, single_ticker: bool) -> pd.DataFrame:
    if downloaded is None or downloaded.empty:
        return pd.DataFrame()
    if single_ticker:
        if isinstance(downloaded.columns, pd.MultiIndex):
            level0 = downloaded.columns.get_level_values(0)
            if ticker in level0:
                return downloaded[ticker].dropna(how="all")
            level1 = downloaded.columns.get_level_values(1)
            if ticker in level1:
                return downloaded.xs(ticker, axis=1, level=1).dropna(how="all")
        return downloaded.dropna(how="all")
    if isinstance(downloaded.columns, pd.MultiIndex):
        level0 = downloaded.columns.get_level_values(0)
        if ticker in level0:
            return downloaded[ticker].dropna(how="all")
        level1 = downloaded.columns.get_level_values(1)
        if ticker in level1:
            return downloaded.xs(ticker, axis=1, level=1).dropna(how="all")
    return pd.DataFrame()


class YahooFinanceProvider:
    def __init__(self, cache_seconds: int = 45, batch_size: int = 20) -> None:
        self.cache_seconds = cache_seconds
        self.batch_size = batch_size
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}

    def fetch_candles_batch(
        self,
        yahoo_symbols: list[str],
        timeframe: str = "5m",
        force_refresh: bool = False,
    ) -> CandleBatchResult:
        if timeframe not in _PERIOD_BY_TIMEFRAME:
            raise ValueError(f"Unsupported timeframe: {timeframe}")

        result = CandleBatchResult(fetched_at=now_ist())
        unique_syms = list(dict.fromkeys(s.strip().upper() for s in yahoo_symbols if s.strip()))
        if not unique_syms:
            return result

        to_fetch: list[str] = []
        now_epoch = time.time()
        with self._lock:
            for sym in unique_syms:
                cached = self._cache.get((sym, timeframe))
                if not force_refresh and cached is not None and (now_epoch - cached[0]) < self.cache_seconds:
                    result.data[sym] = cached[1]
                    result.cache_hit_count += 1
                else:
                    to_fetch.append(sym)

        period = _PERIOD_BY_TIMEFRAME[timeframe]
        rate_limited = False

        for start in range(0, len(to_fetch), self.batch_size):
            chunk = to_fetch[start : start + self.batch_size]
            single = len(chunk) == 1
            raw = None
            last_err: Exception | None = None

            for attempt in range(3):
                try:
                    raw = yf.download(
                        tickers=" ".join(chunk) if not single else chunk[0],
                        period=period,
                        interval=timeframe,
                        group_by="ticker",
                        auto_adjust=False,
                        prepost=False,
                        threads=True,
                        progress=False,
                        timeout=20,
                    )
                    last_err = None
                    break
                except Exception as exc:
                    last_err = exc
                    msg = str(exc).lower()
                    if "rate" in msg or "429" in msg or "too many" in msg:
                        rate_limited = True
                    sleep_s = min(8.0, 1.5 * (2**attempt))
                    logger.warning("yfinance batch attempt %d failed (%s); sleeping %.1fs", attempt + 1, exc, sleep_s)
                    time.sleep(sleep_s)

            if last_err is not None or raw is None or raw.empty:
                for sym in chunk:
                    with self._lock:
                        cached = self._cache.get((sym, timeframe))
                    if cached is not None:
                        result.data[sym] = cached[1]
                        result.errors[sym] = f"Using cached data after fetch error: {last_err or 'empty response'}"
                    else:
                        result.errors[sym] = str(last_err or "No data returned from Yahoo Finance")
                continue

            ref_now = now_ist()
            fetch_epoch = time.time()
            for sym in chunk:
                try:
                    sub = _extract_ticker_df(raw, sym, single_ticker=single)
                    cleaned = sanitize_yahoo_frame(sub, timeframe=timeframe, reference_now=ref_now)
                    if cleaned.empty:
                        with self._lock:
                            cached = self._cache.get((sym, timeframe))
                        if cached is not None:
                            result.data[sym] = cached[1]
                            result.errors[sym] = "Latest Yahoo response empty; serving cached data"
                        else:
                            result.errors[sym] = "No completed candles returned by Yahoo Finance"
                        continue
                    with self._lock:
                        self._cache[(sym, timeframe)] = (fetch_epoch, cleaned)
                    result.data[sym] = cleaned
                except Exception as exc:
                    result.errors[sym] = f"Parse error: {exc}"

            if start + self.batch_size < len(to_fetch):
                time.sleep(0.35)

        if rate_limited:
            result.warning = "Yahoo Finance rate limit encountered; some symbols may be delayed or cached."
        return result

    def is_data_stale(self, latest_bar_ts: datetime | None, stale_seconds: int = 600) -> bool:
        if latest_bar_ts is None:
            return True
        age = (now_ist() - ensure_ist(latest_bar_ts)).total_seconds()
        return age > stale_seconds
