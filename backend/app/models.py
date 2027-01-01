"""PostgreSQL-compatible SQLAlchemy 2.0 ORM models with strict unique constraints."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class StockRecord(Base):
    """Discovered stocks and cumulative intraday watchlist."""

    __tablename__ = "stocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    yahoo_symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    pct_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    mc_rank: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    in_current_source: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    in_nifty500: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    in_nifty100: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source_timestamp: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CandleRecord(Base):
    """Completed intraday OHLCV candles."""

    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candles_symbol_tf_ts"),
        Index("ix_candles_lookup", "symbol", "timeframe", "session_date", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)


class OrbLevelRecord(Base):
    """Daily Opening Range (09:15-09:30 IST) levels per symbol & timeframe."""

    __tablename__ = "orb_levels"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "session_date", name="uq_orb_symbol_tf_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    orb_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    orb_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    orb_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FvgSetupRecord(Base):
    """Detected FVG setup zones and lifecycle states."""

    __tablename__ = "fvg_setups"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "timeframe",
            "session_date",
            "confirm_time",
            "direction",
            name="uq_fvg_symbol_tf_date_confirm_dir",
        ),
        Index("ix_fvg_symbol_tf_date", "symbol", "timeframe", "session_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    breakout_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirm_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    retest_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fvg_top: Mapped[float] = mapped_column(Float, nullable=False)
    fvg_bottom: Mapped[float] = mapped_column(Float, nullable=False)
    stop_level: Mapped[float] = mapped_column(Float, nullable=False)
    breakout_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_vol_baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    rvol: Mapped[float | None] = mapped_column(Float, nullable=True)
    breakout_vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    retest_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    retest_vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ScannerStateRecord(Base):
    """Latest persisted screener row and active setup state per symbol/timeframe/day."""

    __tablename__ = "scanner_states"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "session_date", name="uq_scanner_state_sym_tf_date"),
        Index("ix_scanner_states_date_tf", "session_date", "timeframe"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    mc_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    pct_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    in_current_source: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    in_nifty500: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    in_nifty100: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    orb_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    orb_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    orb_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    orb_breakout: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    fvg_state: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    retest_state: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    volume_confirm: Mapped[str] = mapped_column(String(16), nullable=False, default="NA")
    signal: Mapped[str] = mapped_column(String(16), nullable=False, default="WAITING")
    status_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    active_setup_dir: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_setup_start_bar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_fvg_top: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_fvg_bottom: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_stop_lvl: Mapped[float | None] = mapped_column(Float, nullable=True)
    traded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    eod_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    breakout_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fvg_confirm_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retest_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fvg_top: Mapped[float | None] = mapped_column(Float, nullable=True)
    fvg_bottom: Mapped[float | None] = mapped_column(Float, nullable=True)
    rvol: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)

    reference_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    target: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)

    last_candle_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ConfirmedSignalRecord(Base):
    """First confirmed BUY/SELL signal per symbol/timeframe/trading day (strictly unique)."""

    __tablename__ = "confirmed_signals"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "session_date", name="uq_confirmed_signal_sym_tf_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    signal: Mapped[str] = mapped_column(String(8), nullable=False)  # BUY or SELL
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    breakout_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fvg_confirm_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retest_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reference_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    target: Mapped[float] = mapped_column(Float, nullable=False)
    risk_per_share: Mapped[float] = mapped_column(Float, nullable=False)
    ref_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    fvg_top: Mapped[float | None] = mapped_column(Float, nullable=True)
    fvg_bottom: Mapped[float | None] = mapped_column(Float, nullable=True)
    rvol: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WorkerHeartbeatRecord(Base):
    """Background worker lease and health heartbeat (prevents duplicate instances)."""

    __tablename__ = "worker_heartbeat"

    worker_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    instance_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="STARTING")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_scan_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_scan_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    symbols_scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)


class AppSettingRecord(Base):
    """Persisted configurable screener settings."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
