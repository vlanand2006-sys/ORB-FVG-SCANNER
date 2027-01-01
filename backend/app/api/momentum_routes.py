"""FastAPI endpoints for the separate ORB Momentum Expansion Scanner.

Reuses the existing StockRecord watchlist, CandleRecord persistence, YahooFinanceProvider,
and WorkerHeartbeatRecord — zero changes to the existing ORB + FVG Retest tables or engine.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

import pandas as pd
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.routes import get_scanner_service
from app.config import get_settings
from app.db import get_db
from app.models import CandleRecord, StockRecord, WorkerHeartbeatRecord
from app.providers.moneycontrol import to_yahoo_symbol
from app.schemas import ChartCandle, ChartMarker, ChartZone, Timeframe, Universe
from app.services.scanner import ScannerService
from app.services.settings_service import load_effective_settings
from app.strategy.momentum import (
    ExpansionStage,
    MomentumConfig,
    MomentumResult,
    evaluate_momentum_expansion,
)
from app.time_utils import (
    candle_close_time_ist,
    compute_data_freshness,
    ensure_ist,
    market_status_label,
    timeframe_minutes,
    today_ist,
)

MomentumSort = Literal[
    "freshest",
    "rvol",
    "expansion",
    "pct_change",
    "pullback",
    "nearest_orb",
]

router = APIRouter(prefix="/api/momentum", tags=["momentum-expansion"])


class MomentumRow(BaseModel):
    symbol: str
    yahoo_symbol: str
    company_name: str
    mc_rank: int | None
    price: float | None
    pct_change: float | None
    in_nifty500: bool
    in_nifty100: bool
    in_current_source: bool

    orb_high: float | None
    orb_low: float | None
    orb_direction: str
    breakout_level: float | None
    breakout_time: datetime | None
    expansion_time: datetime | None

    rvol: float | None
    expansion_rvol: float | None
    atr: float | None
    atr_expansion_ratio: float | None
    expansion_body_atr: float | None
    close_location: float | None

    vwap: float | None
    vwap_status: str
    fvg_status: str
    fvg_top: float | None
    fvg_bottom: float | None

    expansion_stage: ExpansionStage | str
    stage_reason: str | None
    distance_from_orb: float | None
    distance_from_orb_pct: float | None
    distance_from_orb_atr: float | None
    bars_since_breakout: int | None

    last_candle_time: datetime | None
    freshness_label: Literal["LIVE", "DELAYED", "STALE"]
    data_delay_seconds: int | None
    is_actionable_live: bool


class MomentumCounts(BaseModel):
    total: int
    fresh_expansion: int
    bullish_expansion: int
    bearish_expansion: int
    continuation: int
    pullback: int
    extended: int
    failed: int
    stale: int


class MomentumResponse(BaseModel):
    session_date: date | None
    timeframe: Timeframe
    universe: Universe
    sort: MomentumSort
    market_status: str
    freshness_label: Literal["LIVE", "DELAYED", "STALE"]
    data_delay_seconds: int | None
    last_fetch_time: datetime | None
    last_candle_time: datetime | None
    scan_interval_seconds: int
    worker_status: str | None
    stale_warning: bool
    warnings: list[str] = Field(default_factory=list)
    counts: MomentumCounts
    config: dict
    rows: list[MomentumRow]
    disclaimer: str = (
        "Informational momentum screening only — not executable fills or investment advice. "
        "No broker integration. Yahoo Finance intraday data is not guaranteed real-time."
    )


class MomentumChartResponse(BaseModel):
    symbol: str
    yahoo_symbol: str
    company_name: str
    timeframe: Timeframe
    session_date: date | None
    orb_high: float | None
    orb_low: float | None
    orb_direction: str
    expansion_stage: str
    stage_reason: str | None
    rvol: float | None
    atr_expansion_ratio: float | None
    vwap: float | None
    vwap_status: str
    distance_from_orb_pct: float | None
    distance_from_orb_atr: float | None
    last_candle_time: datetime | None
    freshness_label: Literal["LIVE", "DELAYED", "STALE"]
    data_delay_seconds: int | None
    is_actionable_live: bool
    data_stale: bool
    warning: str | None = None
    candles: list[ChartCandle] = Field(default_factory=list)
    markers: list[ChartMarker] = Field(default_factory=list)
    zones: list[ChartZone] = Field(default_factory=list)


def _candles_from_db(db: Session, symbol: str, timeframe: str) -> pd.DataFrame:
    """Load persisted completed OHLCV candles from SQLite/PostgreSQL."""
    rows = (
        db.query(CandleRecord)
        .filter(CandleRecord.symbol == symbol, CandleRecord.timeframe == timeframe)
        .order_by(CandleRecord.timestamp.asc())
        .all()
    )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "timestamp": ensure_ist(r.timestamp),
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "volume": r.volume,
            }
            for r in rows
        ]
    )


def _load_symbol_candles(
    db: Session,
    scanner: ScannerService,
    stocks: list[StockRecord],
    timeframe: str,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Fetch cached/live Yahoo candles for the watchlist, falling back cleanly to DB candles."""
    warnings: list[str] = []
    out: dict[str, pd.DataFrame] = {}

    if not stocks:
        return out, warnings

    # First check DB candles if the timeframe already has recent rows, or fetch via cached Yahoo provider
    yahoo_syms = [s.yahoo_symbol for s in stocks]
    try:
        batch = scanner.yahoo.fetch_candles_batch(yahoo_syms, timeframe=timeframe, force_refresh=False)
        if batch.warning:
            warnings.append(batch.warning)
        for s in stocks:
            df = batch.data.get(s.yahoo_symbol)
            if df is not None and not df.empty:
                out[s.symbol] = df
    except Exception as exc:
        warnings.append(f"Live Yahoo fetch unavailable ({exc}); falling back to persisted DB candles.")

    # Fallback to DB candles for any missing symbols (no fabrication!)
    for s in stocks:
        if s.symbol not in out:
            db_df = _candles_from_db(db, s.symbol, timeframe)
            if not db_df.empty:
                out[s.symbol] = db_df

    return out, warnings


def _sort_momentum_rows(rows: list[MomentumRow], sort: MomentumSort) -> list[MomentumRow]:
    if sort == "freshest":
        return sorted(
            rows,
            key=lambda r: (
                r.breakout_time is None,
                -(ensure_ist(r.breakout_time).timestamp() if r.breakout_time else 0.0),
                -(r.expansion_rvol or r.rvol or -1.0),
            ),
        )
    if sort == "rvol":
        return sorted(
            rows,
            key=lambda r: (
                (r.rvol is None and r.expansion_rvol is None),
                -(max(r.rvol or -1.0, r.expansion_rvol or -1.0)),
                r.mc_rank if r.mc_rank is not None else 99999,
            ),
        )
    if sort == "expansion":
        return sorted(
            rows,
            key=lambda r: (
                (r.expansion_body_atr is None and r.atr_expansion_ratio is None),
                -(max(r.expansion_body_atr or -1.0, r.atr_expansion_ratio or -1.0)),
                -(r.rvol or -1.0),
            ),
        )
    if sort == "pct_change":
        return sorted(
            rows,
            key=lambda r: (
                r.pct_change is None,
                -abs(r.pct_change if r.pct_change is not None else 0.0),
                r.mc_rank if r.mc_rank is not None else 99999,
            ),
        )
    if sort == "pullback":
        def pb_rank(r: MomentumRow) -> tuple[int, float, int]:
            if r.expansion_stage == "FVG_PULLBACK":
                tier = 0
            elif r.expansion_stage == "FRESH_EXPANSION":
                tier = 1
            elif r.expansion_stage == "EXPANSION_CONTINUATION":
                tier = 2
            elif r.expansion_stage == "EXTENDED":
                tier = 3
            elif r.expansion_stage == "NONE":
                tier = 4
            else:
                tier = 5
            dist = abs(r.distance_from_orb_pct) if r.distance_from_orb_pct is not None else 9999.0
            return (tier, dist, r.mc_rank if r.mc_rank is not None else 99999)

        return sorted(rows, key=pb_rank)
    # nearest_orb
    return sorted(
        rows,
        key=lambda r: (
            r.distance_from_orb_pct is None,
            abs(r.distance_from_orb_pct) if r.distance_from_orb_pct is not None else 9999.0,
            r.mc_rank if r.mc_rank is not None else 99999,
        ),
    )


def _evaluate_row(
    stock: StockRecord,
    df: pd.DataFrame,
    timeframe: str,
    cfg: MomentumConfig,
    stale_seconds: int,
    today: date,
) -> tuple[MomentumRow, date | None, datetime | None]:
    res: MomentumResult = evaluate_momentum_expansion(df, config=cfg)
    summary = res.summary_for_date(today) or res.latest_summary
    if summary is None:
        return (
            MomentumRow(
                symbol=stock.symbol,
                yahoo_symbol=stock.yahoo_symbol,
                company_name=stock.company_name or stock.symbol,
                mc_rank=stock.mc_rank,
                price=stock.price,
                pct_change=stock.pct_change,
                in_nifty500=stock.in_nifty500,
                in_nifty100=stock.in_nifty100,
                in_current_source=stock.in_current_source,
                orb_high=None,
                orb_low=None,
                orb_direction="NONE",
                breakout_level=None,
                breakout_time=None,
                expansion_time=None,
                rvol=None,
                expansion_rvol=None,
                atr=None,
                atr_expansion_ratio=None,
                expansion_body_atr=None,
                close_location=None,
                vwap=None,
                vwap_status="NA",
                fvg_status="NONE",
                fvg_top=None,
                fvg_bottom=None,
                expansion_stage="NONE",
                stage_reason="NO_CANDLE_DATA",
                distance_from_orb=None,
                distance_from_orb_pct=None,
                distance_from_orb_atr=None,
                bars_since_breakout=None,
                last_candle_time=None,
                freshness_label="STALE",
                data_delay_seconds=None,
                is_actionable_live=False,
            ),
            None,
            None,
        )

    freshness, delay_s = compute_data_freshness(summary.last_bar_time, timeframe, stale_seconds=stale_seconds)
    completed_ts = (
        candle_close_time_ist(summary.last_bar_time, timeframe)
        if summary.last_bar_time is not None
        else None
    )
    is_live = (
        freshness == "LIVE"
        and summary.session_date == today
        and summary.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK")
    )

    price = summary.last_close if (summary.session_date == today and summary.last_close is not None) else (
        stock.price if stock.price is not None else summary.last_close
    )

    row = MomentumRow(
        symbol=stock.symbol,
        yahoo_symbol=stock.yahoo_symbol,
        company_name=stock.company_name or stock.symbol,
        mc_rank=stock.mc_rank,
        price=round(price, 2) if price is not None else None,
        pct_change=stock.pct_change,
        in_nifty500=stock.in_nifty500,
        in_nifty100=stock.in_nifty100,
        in_current_source=stock.in_current_source,
        orb_high=round(summary.or_high, 2) if summary.or_high is not None else None,
        orb_low=round(summary.or_low, 2) if summary.or_low is not None else None,
        orb_direction=summary.orb_direction,
        breakout_level=round(summary.breakout_level, 2) if summary.breakout_level is not None else None,
        breakout_time=summary.breakout_time,
        expansion_time=summary.expansion_time,
        rvol=round(summary.last_rvol, 2) if summary.last_rvol is not None else None,
        expansion_rvol=round(summary.expansion_rvol, 2) if summary.expansion_rvol is not None else None,
        atr=round(summary.last_atr, 2) if summary.last_atr is not None else None,
        atr_expansion_ratio=round(summary.atr_expansion_ratio, 2) if summary.atr_expansion_ratio is not None else None,
        expansion_body_atr=round(summary.expansion_body_atr, 2) if summary.expansion_body_atr is not None else None,
        close_location=summary.close_location,
        vwap=round(summary.last_vwap, 2) if summary.last_vwap is not None else None,
        vwap_status=summary.vwap_status,
        fvg_status=summary.fvg_status,
        fvg_top=round(summary.fvg_top, 2) if summary.fvg_top is not None else None,
        fvg_bottom=round(summary.fvg_bottom, 2) if summary.fvg_bottom is not None else None,
        expansion_stage=summary.expansion_stage,
        stage_reason=summary.stage_reason,
        distance_from_orb=round(summary.distance_from_orb, 2) if summary.distance_from_orb is not None else None,
        distance_from_orb_pct=round(summary.distance_from_orb_pct, 2) if summary.distance_from_orb_pct is not None else None,
        distance_from_orb_atr=round(summary.distance_from_orb_atr, 2) if summary.distance_from_orb_atr is not None else None,
        bars_since_breakout=summary.bars_since_breakout,
        last_candle_time=completed_ts,
        freshness_label=freshness,  # type: ignore[arg-type]
        data_delay_seconds=delay_s,
        is_actionable_live=is_live,
    )
    return row, summary.session_date, summary.last_bar_time


@router.get("", response_model=MomentumResponse)
def get_momentum_scanner(
    timeframe: Timeframe = Query(default="5m"),
    universe: Universe = Query(default="NIFTY500"),
    sort: MomentumSort = Query(default="freshest"),
    stage: str | None = Query(default=None),
    search: str | None = Query(default=None),
    min_rvol: float = Query(default=1.5, ge=0.1, le=20.0),
    min_body_atr: float = Query(default=1.0, ge=0.1, le=10.0),
    use_vwap: bool = Query(default=True),
    db: Session = Depends(get_db),
    scanner: ScannerService = Depends(get_scanner_service),
) -> MomentumResponse:
    env = get_settings()
    eff_settings = load_effective_settings(db)
    today = today_ist()
    mkt_status = market_status_label()
    hb = db.query(WorkerHeartbeatRecord).order_by(WorkerHeartbeatRecord.last_heartbeat_at.desc().nulls_last()).first()
    worker_status = hb.status if hb else None
    last_fetch = hb.last_scan_completed_at if (hb and hb.last_scan_completed_at) else None

    latest_sess = db.query(StockRecord.session_date).order_by(StockRecord.session_date.desc()).first()
    sess_date = latest_sess[0] if latest_sess else None

    cfg = MomentumConfig(
        min_rvol=min_rvol,
        min_body_atr_ratio=min_body_atr,
        use_vwap=use_vwap,
    )
    cfg_dict = {
        "atr_period": cfg.atr_period,
        "vol_lookback": cfg.vol_lookback,
        "min_rvol": cfg.min_rvol,
        "min_body_atr_ratio": cfg.min_body_atr_ratio,
        "close_location_pct": cfg.close_location_pct,
        "use_vwap": cfg.use_vwap,
        "extended_atr_mult": cfg.extended_atr_mult,
        "pullback_atr_tolerance": cfg.pullback_atr_tolerance,
    }

    if sess_date is None:
        return MomentumResponse(
            session_date=None,
            timeframe=timeframe,
            universe=universe,
            sort=sort,
            market_status=mkt_status,
            freshness_label="STALE",
            data_delay_seconds=None,
            last_fetch_time=ensure_ist(last_fetch) if last_fetch else None,
            last_candle_time=None,
            scan_interval_seconds=env.worker_interval_seconds,
            worker_status=worker_status,
            stale_warning=True,
            warnings=["No stocks discovered yet. Run the scanner worker first."],
            counts=MomentumCounts(
                total=0,
                fresh_expansion=0,
                bullish_expansion=0,
                bearish_expansion=0,
                continuation=0,
                pullback=0,
                extended=0,
                failed=0,
                stale=0,
            ),
            config=cfg_dict,
            rows=[],
        )

    all_stocks = (
        db.query(StockRecord)
        .filter(StockRecord.session_date == sess_date)
        .order_by(StockRecord.mc_rank.asc().nulls_last(), StockRecord.symbol.asc())
        .all()
    )
    eligible: list[StockRecord] = []
    for s in all_stocks:
        if universe == "NIFTY100" and not s.in_nifty100:
            continue
        if universe == "NIFTY500" and not s.in_nifty500:
            continue
        if s.price is not None and not (eff_settings.min_price <= s.price <= eff_settings.max_price):
            continue
        if search:
            q = search.strip().lower()
            if q not in s.symbol.lower() and q not in (s.company_name or "").lower():
                continue
        eligible.append(s)

    candle_map, warnings = _load_symbol_candles(db, scanner, eligible, timeframe)

    rows: list[MomentumRow] = []
    newest_open: datetime | None = None
    effective_sess: date | None = None

    for s in eligible:
        df = candle_map.get(s.symbol, pd.DataFrame())
        row, eff_d, last_open = _evaluate_row(
            stock=s,
            df=df,
            timeframe=timeframe,
            cfg=cfg,
            stale_seconds=env.stale_data_seconds,
            today=today,
        )
        rows.append(row)
        if eff_d is not None and (effective_sess is None or eff_d > effective_sess):
            effective_sess = eff_d
        if last_open is not None and (newest_open is None or ensure_ist(last_open) > ensure_ist(newest_open)):
            newest_open = last_open

    agg_freshness, agg_delay = compute_data_freshness(
        newest_open,
        timeframe,
        stale_seconds=env.stale_data_seconds,
    )
    completed_candle = candle_close_time_ist(newest_open, timeframe) if newest_open else None

    counts = MomentumCounts(
        total=len(rows),
        fresh_expansion=sum(1 for r in rows if r.expansion_stage == "FRESH_EXPANSION"),
        bullish_expansion=sum(
            1
            for r in rows
            if r.orb_direction == "BULLISH"
            and r.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK", "EXTENDED")
        ),
        bearish_expansion=sum(
            1
            for r in rows
            if r.orb_direction == "BEARISH"
            and r.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK", "EXTENDED")
        ),
        continuation=sum(1 for r in rows if r.expansion_stage == "EXPANSION_CONTINUATION"),
        pullback=sum(1 for r in rows if r.expansion_stage == "FVG_PULLBACK"),
        extended=sum(1 for r in rows if r.expansion_stage == "EXTENDED"),
        failed=sum(1 for r in rows if r.expansion_stage == "FAILED_EXPANSION"),
        stale=sum(1 for r in rows if r.freshness_label != "LIVE"),
    )

    if stage and stage.upper() != "ALL":
        target = stage.upper()
        if target == "BULLISH_EXPANSION":
            rows = [
                r
                for r in rows
                if r.orb_direction == "BULLISH"
                and r.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK", "EXTENDED")
            ]
        elif target == "BEARISH_EXPANSION":
            rows = [
                r
                for r in rows
                if r.orb_direction == "BEARISH"
                and r.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK", "EXTENDED")
            ]
        else:
            rows = [r for r in rows if r.expansion_stage == target]

    sorted_rows = _sort_momentum_rows(rows, sort)
    stale_warning = agg_freshness != "LIVE"
    if stale_warning and not any("stale" in w.lower() or "delayed" in w.lower() for w in warnings):
        if effective_sess and effective_sess != today:
            warnings.append(
                f"Showing latest completed session ({effective_sess.isoformat()}); historical momentum classifications are NOT actionable live signals."
            )
        else:
            warnings.append(
                f"Market data is {agg_freshness} (Yahoo Finance is not guaranteed real-time); do not treat stale states as live entries."
            )

    return MomentumResponse(
        session_date=effective_sess or sess_date,
        timeframe=timeframe,
        universe=universe,
        sort=sort,
        market_status=mkt_status,
        freshness_label=agg_freshness,  # type: ignore[arg-type]
        data_delay_seconds=agg_delay,
        last_fetch_time=ensure_ist(last_fetch) if last_fetch else None,
        last_candle_time=completed_candle,
        scan_interval_seconds=env.worker_interval_seconds,
        worker_status=worker_status,
        stale_warning=stale_warning,
        warnings=warnings,
        counts=counts,
        config=cfg_dict,
        rows=sorted_rows,
    )


@router.get("/chart/{symbol}", response_model=MomentumChartResponse)
def get_momentum_chart(
    symbol: str,
    timeframe: Timeframe = Query(default="5m"),
    min_rvol: float = Query(default=1.5, ge=0.1, le=20.0),
    min_body_atr: float = Query(default=1.0, ge=0.1, le=10.0),
    use_vwap: bool = Query(default=True),
    db: Session = Depends(get_db),
    scanner: ScannerService = Depends(get_scanner_service),
) -> MomentumChartResponse:
    clean_sym = symbol.strip().upper().replace(".NS", "")
    yahoo_sym = to_yahoo_symbol(clean_sym)
    stock = db.query(StockRecord).filter_by(symbol=clean_sym).first()
    company_name = stock.company_name if stock else clean_sym

    warning: str | None = None
    df = pd.DataFrame()
    try:
        batch = scanner.yahoo.fetch_candles_batch([yahoo_sym], timeframe=timeframe, force_refresh=False)
        df = batch.data.get(yahoo_sym, pd.DataFrame())
        warning = batch.errors.get(yahoo_sym) or batch.warning
    except Exception as exc:
        warning = f"Live Yahoo fetch unavailable ({exc}); checking persisted DB candles."

    if df.empty:
        df = _candles_from_db(db, clean_sym, timeframe)

    if df.empty:
        return MomentumChartResponse(
            symbol=clean_sym,
            yahoo_symbol=yahoo_sym,
            company_name=company_name,
            timeframe=timeframe,
            session_date=None,
            orb_high=None,
            orb_low=None,
            orb_direction="NONE",
            expansion_stage="NONE",
            stage_reason="NO_CANDLE_DATA",
            rvol=None,
            atr_expansion_ratio=None,
            vwap=None,
            vwap_status="NA",
            distance_from_orb_pct=None,
            distance_from_orb_atr=None,
            last_candle_time=None,
            freshness_label="STALE",
            data_delay_seconds=None,
            is_actionable_live=False,
            data_stale=True,
            warning=warning or f"No completed candles available for {yahoo_sym}.",
        )

    cfg = MomentumConfig(min_rvol=min_rvol, min_body_atr_ratio=min_body_atr, use_vwap=use_vwap)
    res = evaluate_momentum_expansion(df, config=cfg)
    today = today_ist()
    summary = res.summary_for_date(today) or res.latest_summary
    if summary is None:
        return MomentumChartResponse(
            symbol=clean_sym,
            yahoo_symbol=yahoo_sym,
            company_name=company_name,
            timeframe=timeframe,
            session_date=None,
            orb_high=None,
            orb_low=None,
            orb_direction="NONE",
            expansion_stage="NONE",
            stage_reason="NO_CANDLE_DATA",
            rvol=None,
            atr_expansion_ratio=None,
            vwap=None,
            vwap_status="NA",
            distance_from_orb_pct=None,
            distance_from_orb_atr=None,
            last_candle_time=None,
            freshness_label="STALE",
            data_delay_seconds=None,
            is_actionable_live=False,
            data_stale=True,
            warning=warning or "Insufficient candle history.",
        )

    sess_date = summary.session_date
    sess_bars = res.bars[res.bars["timestamp"].dt.date == sess_date]
    tf_min = timeframe_minutes(timeframe)
    freshness, delay_s = compute_data_freshness(
        summary.last_bar_time,
        timeframe,
        stale_seconds=get_settings().stale_data_seconds,
    )
    is_live = (
        freshness == "LIVE"
        and sess_date == today
        and summary.expansion_stage in ("FRESH_EXPANSION", "EXPANSION_CONTINUATION", "FVG_PULLBACK")
    )

    candles: list[ChartCandle] = []
    for row in sess_bars.itertuples(index=False):
        ts = ensure_ist(row.timestamp.to_pydatetime())
        epoch = int(ts.timestamp())
        vw_val = float(row.vwap) if row.vwap == row.vwap else None
        oh_val = float(row.or_high) if (row.or_high == row.or_high and ts.time() >= datetime(2000, 1, 1, 9, 30).time()) else None
        ol_val = float(row.or_low) if (row.or_low == row.or_low and ts.time() >= datetime(2000, 1, 1, 9, 30).time()) else None
        vol_val = float(row.volume) if row.volume == row.volume else None
        candles.append(
            ChartCandle(
                time=epoch,
                iso_time=ts.isoformat(),
                open=round(float(row.open), 4),
                high=round(float(row.high), 4),
                low=round(float(row.low), 4),
                close=round(float(row.close), 4),
                volume=vol_val,
                vwap=round(vw_val, 4) if vw_val is not None else None,
                orb_high=round(oh_val, 4) if oh_val is not None else None,
                orb_low=round(ol_val, 4) if ol_val is not None else None,
            )
        )

    markers: list[ChartMarker] = []
    for ev in res.events:
        ev_ts = ensure_ist(ev.timestamp)
        if ev_ts.date() != sess_date:
            continue
        epoch = int(ev_ts.timestamp())
        bull = ev.direction == "BULLISH"
        if ev.event_type == "ORB_BREAKOUT":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="belowBar" if bull else "aboveBar",
                    color="#38bdf8",
                    shape="circle",
                    text="BRK↑" if bull else "BRK↓",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type == "EXPANSION":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="belowBar" if bull else "aboveBar",
                    color="#10b981" if (bull and is_live) else ("#ef4444" if (not bull and is_live) else "#94a3b8"),
                    shape="arrowUp" if bull else "arrowDown",
                    text="EXP↑" if bull else "EXP↓",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type == "PULLBACK":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="belowBar" if bull else "aboveBar",
                    color="#f59e0b",
                    shape="circle",
                    text="PB",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type == "FAILED_EXPANSION":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="aboveBar" if bull else "belowBar",
                    color="#94a3b8",
                    shape="square",
                    text="FAIL",
                    event_type=ev.event_type,
                )
            )

    last_epoch = candles[-1].time if candles else 0
    zones: list[ChartZone] = []
    for z in res.fvg_zones:
        z_conf = ensure_ist(z.confirm_time)
        if z_conf.date() != sess_date:
            continue
        start_ep = int(ensure_ist(z.start_time).timestamp())
        end_ep = int(ensure_ist(z.retest_time).timestamp()) if z.retest_time else max(
            int(z_conf.timestamp()) + tf_min * 60 * 2,
            last_epoch,
        )
        zones.append(
            ChartZone(
                direction=z.direction,
                start_time=start_ep,
                end_time=end_ep,
                top=round(z.top, 4),
                bottom=round(z.bottom, 4),
                status="REJECTED" if z.invalidated else ("CONFIRMED" if z.retested else "ACTIVE"),
                reason="INVALIDATED" if z.invalidated else ("RETESTED" if z.retested else "OPEN_FVG"),
            )
        )

    if freshness != "LIVE" and not warning:
        warning = (
            f"Showing {sess_date.isoformat()} ({freshness}) — historical/stale momentum markers are NOT actionable live entries."
        )

    return MomentumChartResponse(
        symbol=clean_sym,
        yahoo_symbol=yahoo_sym,
        company_name=company_name,
        timeframe=timeframe,
        session_date=sess_date,
        orb_high=round(summary.or_high, 4) if summary.or_high is not None else None,
        orb_low=round(summary.or_low, 4) if summary.or_low is not None else None,
        orb_direction=summary.orb_direction,
        expansion_stage=summary.expansion_stage,
        stage_reason=summary.stage_reason,
        rvol=round(summary.last_rvol, 2) if summary.last_rvol is not None else None,
        atr_expansion_ratio=round(summary.atr_expansion_ratio, 2) if summary.atr_expansion_ratio is not None else None,
        vwap=round(summary.last_vwap, 4) if summary.last_vwap is not None else None,
        vwap_status=summary.vwap_status,
        distance_from_orb_pct=round(summary.distance_from_orb_pct, 2) if summary.distance_from_orb_pct is not None else None,
        distance_from_orb_atr=round(summary.distance_from_orb_atr, 2) if summary.distance_from_orb_atr is not None else None,
        last_candle_time=candle_close_time_ist(summary.last_bar_time, timeframe) if summary.last_bar_time else None,
        freshness_label=freshness,  # type: ignore[arg-type]
        data_delay_seconds=delay_s,
        is_actionable_live=is_live,
        data_stale=freshness != "LIVE",
        warning=warning,
        candles=candles,
        markers=markers,
        zones=zones,
    )
