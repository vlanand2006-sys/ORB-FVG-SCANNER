"""Pydantic response and request schemas for the FastAPI backend."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Timeframe = Literal["1m", "5m", "15m"]
Universe = Literal["NIFTY500", "NIFTY100"]
SignalType = Literal["BUY", "SELL", "WAITING", "REJECTED", "EXPIRED"]
SortMode = Literal["rank", "fvg_priority", "completion", "rvol", "pct_change"]


class HealthResponse(BaseModel):
    status: str
    database_ok: bool
    timestamp_ist: datetime
    worker_status: str | None = None
    worker_last_heartbeat: datetime | None = None
    version: str = "0.1.0"


class MarketStatusResponse(BaseModel):
    status: str
    is_open: bool
    timezone: str = "Asia/Kolkata"
    current_time_ist: datetime
    session_date: date
    opening_range: str = "09:15-09:30 IST"
    entry_window: str = "09:30-14:30 IST"
    exit_window: str = "15:10-15:30 IST"
    data_disclaimer: str = (
        "Intraday OHLCV comes from Yahoo Finance and is NOT guaranteed real-time. "
        "Signals are informational reference values only, not executable fills."
    )


class SettingsPayload(BaseModel):
    default_timeframe: Timeframe = "5m"
    min_price: float = Field(default=200.0, ge=0.0)
    max_price: float = Field(default=7000.0, ge=1.0)
    use_vwap: bool = True
    use_vol: bool = True
    vol_mult: float = Field(default=1.5, ge=0.1, le=20.0)
    max_wait_candles: int = Field(default=6, ge=1, le=50)
    risk_reward: float = Field(default=2.0, ge=0.5, le=20.0)
    risk_pct: float = Field(default=0.5, ge=0.05, le=10.0)
    initial_capital: float = Field(default=100000.0, ge=1000.0)
    admin_protected: bool = False


class SettingsUpdateRequest(BaseModel):
    default_timeframe: Timeframe | None = None
    min_price: float | None = Field(default=None, ge=0.0)
    max_price: float | None = Field(default=None, ge=1.0)
    use_vwap: bool | None = None
    use_vol: bool | None = None
    vol_mult: float | None = Field(default=None, ge=0.1, le=20.0)
    max_wait_candles: int | None = Field(default=None, ge=1, le=50)
    risk_reward: float | None = Field(default=None, ge=0.5, le=20.0)
    risk_pct: float | None = Field(default=None, ge=0.05, le=10.0)
    initial_capital: float | None = Field(default=None, ge=1000.0)


class StockListItem(BaseModel):
    symbol: str
    yahoo_symbol: str
    company_name: str
    mc_rank: int | None
    price: float | None
    pct_change: float | None
    volume: float | None
    volume_multiple: float | None
    avg_volume: float | None
    in_current_source: bool
    in_nifty500: bool
    in_nifty100: bool
    session_date: date
    source_timestamp: str | None = None
    last_seen_at: datetime


class StocksResponse(BaseModel):
    session_date: date | None
    universe: str
    count: int
    current_source_count: int
    cumulative_count: int
    price_range: tuple[float, float]
    stocks: list[StockListItem]
    warnings: list[str] = Field(default_factory=list)


class ScannerRow(BaseModel):
    symbol: str
    yahoo_symbol: str
    company_name: str
    mc_rank: int | None
    price: float | None
    pct_change: float | None
    volume: float | None
    volume_multiple: float | None
    in_current_source: bool
    in_nifty500: bool
    in_nifty100: bool

    orb_high: float | None
    orb_low: float | None
    orb_complete: bool
    orb_breakout: str
    fvg_state: str
    retest_state: str
    volume_confirm: str
    signal: str
    signal_mode: Literal["LIVE", "HISTORICAL", "STALE"] = "HISTORICAL"
    freshness_label: Literal["LIVE", "DELAYED", "STALE"] = "STALE"
    data_delay_seconds: int | None = None
    is_actionable_live: bool = False
    status_reason: str | None

    breakout_time: datetime | None
    fvg_confirm_time: datetime | None
    retest_time: datetime | None
    fvg_top: float | None
    fvg_bottom: float | None
    rvol: float | None
    vwap: float | None

    reference_price: float | None
    stop_loss: float | None
    target: float | None
    ref_quantity: int | None
    traded: bool
    eod_closed: bool

    last_candle_time: datetime | None
    data_stale: bool
    data_error: str | None
    updated_at: datetime


class ScannerCounts(BaseModel):
    total: int
    buy: int
    sell: int
    waiting: int
    rejected: int
    expired: int
    stale: int
    historical_signals: int = 0


class ScannerResponse(BaseModel):
    session_date: date | None
    timeframe: Timeframe
    universe: Universe
    sort: SortMode
    last_updated: datetime | None
    last_fetch_time: datetime | None = None
    last_candle_time: datetime | None = None
    data_delay_seconds: int | None = None
    freshness_label: Literal["LIVE", "DELAYED", "STALE"] = "STALE"
    scan_interval_seconds: int = 60
    worker_status: str | None = None
    market_status: str
    stale_warning: bool
    warnings: list[str] = Field(default_factory=list)
    counts: ScannerCounts
    price_range: tuple[float, float]
    rows: list[ScannerRow]
    disclaimer: str = (
        "Reference prices, stop loss, target, and quantity are informational only — "
        "not executable fills or investment advice."
    )


class FvgZoneResponse(BaseModel):
    direction: str
    breakout_time: datetime
    confirm_time: datetime
    retest_time: datetime | None
    fvg_top: float
    fvg_bottom: float
    stop_level: float
    rvol: float | None
    status: str
    reason: str | None


class StockDetailResponse(BaseModel):
    row: ScannerRow
    fvg_zones: list[FvgZoneResponse] = Field(default_factory=list)
    confirmed_signal: dict | None = None
    settings: SettingsPayload


class ChartCandle(BaseModel):
    time: int  # Unix epoch seconds for Lightweight Charts
    iso_time: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    vwap: float | None
    orb_high: float | None
    orb_low: float | None


class ChartMarker(BaseModel):
    time: int
    position: Literal["aboveBar", "belowBar", "inBar"]
    color: str
    shape: Literal["circle", "square", "arrowUp", "arrowDown"]
    text: str
    event_type: str


class ChartZone(BaseModel):
    direction: str
    start_time: int
    end_time: int
    top: float
    bottom: float
    status: str
    reason: str | None


class ChartResponse(BaseModel):
    symbol: str
    yahoo_symbol: str
    company_name: str
    timeframe: Timeframe
    session_date: date | None
    orb_high: float | None
    orb_low: float | None
    signal: str
    signal_mode: Literal["LIVE", "HISTORICAL", "STALE"] = "HISTORICAL"
    freshness_label: Literal["LIVE", "DELAYED", "STALE"] = "STALE"
    data_delay_seconds: int | None = None
    is_actionable_live: bool = False
    status_reason: str | None
    reference_price: float | None
    stop_loss: float | None
    target: float | None
    ref_quantity: int | None
    rvol: float | None
    vwap: float | None
    last_candle_time: datetime | None = None
    data_stale: bool
    warning: str | None = None
    candles: list[ChartCandle] = Field(default_factory=list)
    markers: list[ChartMarker] = Field(default_factory=list)
    zones: list[ChartZone] = Field(default_factory=list)


class RefreshResponse(BaseModel):
    ok: bool
    timeframe: Timeframe
    session_date: date
    discovered_count: int
    scanned_count: int
    buy_count: int
    sell_count: int
    warnings: list[str] = Field(default_factory=list)
    duration_ms: int
