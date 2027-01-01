"""FastAPI endpoints for ORB + FVG Retest (NSE) Screener."""

from __future__ import annotations

import hmac
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import (
    ConfirmedSignalRecord,
    FvgSetupRecord,
    ScannerStateRecord,
    StockRecord,
    WorkerHeartbeatRecord,
)
from app.providers.moneycontrol import to_yahoo_symbol
from app.schemas import (
    ChartCandle,
    ChartMarker,
    ChartResponse,
    ChartZone,
    FvgZoneResponse,
    HealthResponse,
    MarketStatusResponse,
    RefreshResponse,
    ScannerCounts,
    ScannerResponse,
    ScannerRow,
    SettingsPayload,
    SettingsUpdateRequest,
    SortMode,
    StockDetailResponse,
    StockListItem,
    StocksResponse,
    Timeframe,
    Universe,
)
from app.services.scanner import ScannerService
from app.services.settings_service import load_effective_settings, to_strategy_config, update_settings
from app.strategy.engine import evaluate_strategy
from app.time_utils import (
    candle_close_time_ist,
    compute_data_freshness,
    ensure_ist,
    is_nse_market_open,
    market_status_label,
    now_ist,
    timeframe_minutes,
    today_ist,
)

router = APIRouter(prefix="/api", tags=["screener"])

_scanner_service: ScannerService | None = None


def get_scanner_service() -> ScannerService:
    global _scanner_service
    if _scanner_service is None:
        _scanner_service = ScannerService()
    return _scanner_service


def require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    expected = get_settings().admin_api_key.strip()
    if not expected:
        return
    if not x_admin_key or not hmac.compare_digest(x_admin_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header.",
        )


def _latest_session_date(db: Session, timeframe: str) -> date | None:
    today = today_ist()
    has_today = (
        db.query(ScannerStateRecord.id)
        .filter(ScannerStateRecord.session_date == today, ScannerStateRecord.timeframe == timeframe)
        .first()
    )
    if has_today:
        return today
    latest = (
        db.query(ScannerStateRecord.session_date)
        .filter(ScannerStateRecord.timeframe == timeframe)
        .order_by(ScannerStateRecord.session_date.desc())
        .first()
    )
    return latest[0] if latest else None


def _classify_signal_mode(last_candle_time: datetime | None, freshness_label: str) -> str:
    if last_candle_time is None:
        return "HISTORICAL"
    if ensure_ist(last_candle_time).date() != today_ist():
        return "HISTORICAL"
    if freshness_label != "LIVE":
        return "STALE"
    return "LIVE"


def _row_to_schema(rec: ScannerStateRecord, stale_seconds: int = 600) -> ScannerRow:
    freshness_label, delay_seconds = compute_data_freshness(
        rec.last_candle_time,
        rec.timeframe,
        stale_seconds=stale_seconds,
    )
    if rec.data_stale and freshness_label == "LIVE":
        freshness_label = "STALE"
    mode = _classify_signal_mode(rec.last_candle_time, freshness_label)
    is_live = mode == "LIVE" and freshness_label == "LIVE" and rec.signal in ("BUY", "SELL")
    completed_ts = (
        candle_close_time_ist(rec.last_candle_time, rec.timeframe)
        if rec.last_candle_time is not None
        else None
    )
    return ScannerRow(
        symbol=rec.symbol,
        yahoo_symbol=to_yahoo_symbol(rec.symbol),
        company_name=rec.company_name or rec.symbol,
        mc_rank=rec.mc_rank,
        price=rec.price,
        pct_change=rec.pct_change,
        volume=rec.volume,
        volume_multiple=rec.volume_multiple,
        in_current_source=rec.in_current_source,
        in_nifty500=rec.in_nifty500,
        in_nifty100=rec.in_nifty100,
        orb_high=rec.orb_high,
        orb_low=rec.orb_low,
        orb_complete=rec.orb_complete,
        orb_breakout=rec.orb_breakout,
        fvg_state=rec.fvg_state,
        retest_state=rec.retest_state,
        volume_confirm=rec.volume_confirm,
        signal=rec.signal,
        signal_mode=mode,  # type: ignore[arg-type]
        freshness_label=freshness_label,  # type: ignore[arg-type]
        data_delay_seconds=delay_seconds,
        is_actionable_live=is_live,
        status_reason=rec.status_reason,
        breakout_time=rec.breakout_time,
        fvg_confirm_time=rec.fvg_confirm_time,
        retest_time=rec.retest_time,
        fvg_top=rec.fvg_top,
        fvg_bottom=rec.fvg_bottom,
        rvol=rec.rvol,
        vwap=rec.vwap,
        reference_price=rec.reference_price,
        stop_loss=rec.stop_loss,
        target=rec.target,
        ref_quantity=rec.ref_quantity,
        traded=rec.traded,
        eod_closed=rec.eod_closed,
        last_candle_time=completed_ts,
        data_stale=(freshness_label != "LIVE") or rec.data_stale,
        data_error=rec.data_error,
        updated_at=rec.updated_at,
    )


def _completion_score(row: ScannerRow) -> int:
    if row.signal in ("BUY", "SELL"):
        return 5
    if row.signal == "WAITING" and row.retest_state == "WAITING":
        return 4
    if row.fvg_state in ("BULLISH", "BEARISH"):
        return 3
    if row.orb_breakout in ("BULLISH", "BEARISH"):
        return 2
    if row.orb_complete:
        return 1
    return 0


def _fvg_priority_rank(row: ScannerRow) -> tuple[int, int]:
    """Exact priority order for 'FVG Priority' sort option:

    0. Valid bullish or bearish FVG formed, waiting for retest confirmation.
    1. Confirmed BUY/SELL signals (live actionable before historical/stale).
    2. Other developing WAITING stocks (breakout formed / ORB complete / scanning).
    3. EXPIRED / REJECTED setups.
    """
    if (
        row.fvg_state in ("BULLISH", "BEARISH")
        and row.retest_state == "WAITING"
        and row.signal == "WAITING"
    ):
        return (0, 0)
    if row.signal in ("BUY", "SELL"):
        return (1, 0 if row.is_actionable_live else 1)
    if row.signal == "WAITING":
        if row.orb_breakout in ("BULLISH", "BEARISH"):
            return (2, 0)
        return (2, 1 if row.orb_complete else 2)
    return (3, 0 if row.signal == "EXPIRED" else 1)


def _sort_rows(rows: list[ScannerRow], sort: SortMode) -> list[ScannerRow]:
    if sort == "fvg_priority":
        return sorted(
            rows,
            key=lambda r: (
                _fvg_priority_rank(r),
                -(r.rvol if r.rvol is not None else -1.0),
                r.mc_rank if r.mc_rank is not None else 99999,
                r.symbol,
            ),
        )
    if sort == "completion":
        return sorted(
            rows,
            key=lambda r: (
                -_completion_score(r),
                -(r.rvol if r.rvol is not None else -1.0),
                r.mc_rank if r.mc_rank is not None else 99999,
            ),
        )
    if sort == "rvol":
        return sorted(
            rows,
            key=lambda r: (
                r.rvol is None,
                -(r.rvol if r.rvol is not None else -1.0),
                r.mc_rank if r.mc_rank is not None else 99999,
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
    return sorted(
        rows,
        key=lambda r: (
            r.mc_rank is None,
            r.mc_rank if r.mc_rank is not None else 99999,
            r.symbol,
        ),
    )


@router.get("/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db)) -> HealthResponse:
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    hb = db.query(WorkerHeartbeatRecord).order_by(WorkerHeartbeatRecord.last_heartbeat_at.desc().nulls_last()).first()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database_ok=db_ok,
        timestamp_ist=now_ist(),
        worker_status=hb.status if hb else None,
        worker_last_heartbeat=hb.last_heartbeat_at if hb else None,
    )


@router.get("/market-status", response_model=MarketStatusResponse)
def get_market_status() -> MarketStatusResponse:
    now = now_ist()
    return MarketStatusResponse(
        status=market_status_label(now),
        is_open=is_nse_market_open(now),
        current_time_ist=now,
        session_date=now.date(),
    )


@router.get("/settings", response_model=SettingsPayload)
def get_app_settings(db: Session = Depends(get_db)) -> SettingsPayload:
    return load_effective_settings(db)


@router.get("/stocks", response_model=StocksResponse)
def list_stocks(
    universe: Universe = Query(default="NIFTY500"),
    current_only: bool = Query(default=False),
    include_all_prices: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> StocksResponse:
    cfg = load_effective_settings(db)
    latest_rec = db.query(StockRecord.session_date).order_by(StockRecord.session_date.desc()).first()
    sess_date = latest_rec[0] if latest_rec else None
    if sess_date is None:
        return StocksResponse(
            session_date=None,
            universe=universe,
            count=0,
            current_source_count=0,
            cumulative_count=0,
            price_range=(cfg.min_price, cfg.max_price),
            stocks=[],
            warnings=["No stocks discovered yet. Run the worker or POST /api/admin/refresh."],
        )

    rows = (
        db.query(StockRecord)
        .filter(StockRecord.session_date == sess_date)
        .order_by(StockRecord.mc_rank.asc().nulls_last(), StockRecord.symbol.asc())
        .all()
    )
    cumulative_count = len(rows)
    current_source_count = sum(1 for r in rows if r.in_current_source)

    filtered: list[StockListItem] = []
    for r in rows:
        if current_only and not r.in_current_source:
            continue
        if universe == "NIFTY100" and not r.in_nifty100:
            continue
        if universe == "NIFTY500" and not r.in_nifty500:
            continue
        if not include_all_prices and r.price is not None and not (cfg.min_price <= r.price <= cfg.max_price):
            continue
        filtered.append(
            StockListItem(
                symbol=r.symbol,
                yahoo_symbol=r.yahoo_symbol,
                company_name=r.company_name,
                mc_rank=r.mc_rank,
                price=r.price,
                pct_change=r.pct_change,
                volume=r.volume,
                volume_multiple=r.volume_multiple,
                avg_volume=r.avg_volume,
                in_current_source=r.in_current_source,
                in_nifty500=r.in_nifty500,
                in_nifty100=r.in_nifty100,
                session_date=r.session_date,
                source_timestamp=r.source_timestamp,
                last_seen_at=r.last_seen_at,
            )
        )

    warnings: list[str] = []
    if current_source_count < 100:
        warnings.append(
            f"Moneycontrol public Volume Shockers snapshot contains {current_source_count} records; "
            f"cumulative watchlist holds {cumulative_count} discovered symbols."
        )
    return StocksResponse(
        session_date=sess_date,
        universe=universe,
        count=len(filtered),
        current_source_count=current_source_count,
        cumulative_count=cumulative_count,
        price_range=(cfg.min_price, cfg.max_price),
        stocks=filtered,
        warnings=warnings,
    )


@router.get("/scanner", response_model=ScannerResponse)
def get_scanner(
    timeframe: Timeframe = Query(default="5m"),
    universe: Universe = Query(default="NIFTY500"),
    sort: SortMode = Query(default="rank"),
    signal: str | None = Query(default=None),
    min_price: float | None = Query(default=None, ge=0.0),
    max_price: float | None = Query(default=None, ge=1.0),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ScannerResponse:
    cfg = load_effective_settings(db)
    env = get_settings()
    eff_min = cfg.min_price if min_price is None else min_price
    eff_max = cfg.max_price if max_price is None else max_price
    sess_date = _latest_session_date(db, timeframe)
    mkt_status = market_status_label()
    hb = db.query(WorkerHeartbeatRecord).order_by(WorkerHeartbeatRecord.last_heartbeat_at.desc().nulls_last()).first()
    worker_status = hb.status if hb else None
    last_fetch_time = hb.last_scan_completed_at if (hb and hb.last_scan_completed_at) else None

    if sess_date is None:
        return ScannerResponse(
            session_date=None,
            timeframe=timeframe,
            universe=universe,
            sort=sort,
            last_updated=None,
            last_fetch_time=ensure_ist(last_fetch_time) if last_fetch_time else None,
            last_candle_time=None,
            data_delay_seconds=None,
            freshness_label="STALE",
            scan_interval_seconds=env.worker_interval_seconds,
            worker_status=worker_status,
            market_status=mkt_status,
            stale_warning=True,
            warnings=["No scanner data persisted yet for this timeframe. Trigger a refresh or wait for the worker."],
            counts=ScannerCounts(total=0, buy=0, sell=0, waiting=0, rejected=0, expired=0, stale=0),
            price_range=(eff_min, eff_max),
            rows=[],
        )

    records = (
        db.query(ScannerStateRecord)
        .filter(ScannerStateRecord.session_date == sess_date, ScannerStateRecord.timeframe == timeframe)
        .all()
    )

    warnings: list[str] = []
    if sess_date != today_ist():
        warnings.append(f"Showing last scanned session ({sess_date.isoformat()}), not today's live session.")

    rows: list[ScannerRow] = []
    last_updated: datetime | None = None
    newest_raw_candle_open: datetime | None = None
    for rec in records:
        if universe == "NIFTY100" and not rec.in_nifty100:
            continue
        if universe == "NIFTY500" and not rec.in_nifty500:
            continue
        # Never hide active/confirmed setups because of price filter drift
        is_active_or_confirmed = rec.traded or rec.signal in ("BUY", "SELL") or (rec.active_setup_dir != 0)
        if not is_active_or_confirmed and rec.price is not None and not (eff_min <= rec.price <= eff_max):
            continue
        if search:
            q = search.strip().lower()
            if q not in rec.symbol.lower() and q not in (rec.company_name or "").lower():
                continue
        row = _row_to_schema(rec, stale_seconds=env.stale_data_seconds)
        if last_updated is None or ensure_ist(rec.updated_at) > ensure_ist(last_updated):
            last_updated = rec.updated_at
        if rec.last_candle_time is not None:
            if newest_raw_candle_open is None or ensure_ist(rec.last_candle_time) > ensure_ist(newest_raw_candle_open):
                newest_raw_candle_open = rec.last_candle_time
        rows.append(row)

    eff_fetch = last_fetch_time or last_updated
    agg_freshness, agg_delay = compute_data_freshness(
        newest_raw_candle_open,
        timeframe,
        stale_seconds=env.stale_data_seconds,
    )
    completed_candle_ts = (
        candle_close_time_ist(newest_raw_candle_open, timeframe)
        if newest_raw_candle_open is not None
        else None
    )

    # Compute counts BEFORE optional signal tab filter so KPI cards stay accurate.
    # BUY and SELL count ONLY live actionable signals (never stale/historical).
    counts = ScannerCounts(
        total=len(rows),
        buy=sum(1 for r in rows if r.signal == "BUY" and r.is_actionable_live),
        sell=sum(1 for r in rows if r.signal == "SELL" and r.is_actionable_live),
        waiting=sum(1 for r in rows if r.signal == "WAITING"),
        rejected=sum(1 for r in rows if r.signal == "REJECTED"),
        expired=sum(1 for r in rows if r.signal == "EXPIRED"),
        stale=sum(1 for r in rows if r.data_stale),
        historical_signals=sum(1 for r in rows if r.signal in ("BUY", "SELL") and not r.is_actionable_live),
    )

    if signal and signal.upper() != "ALL":
        target_sig = signal.upper()
        if target_sig == "CLOSED":
            rows = [r for r in rows if r.signal in ("EXPIRED", "REJECTED")]
        elif target_sig in ("BUY", "SELL"):
            rows = [r for r in rows if r.signal == target_sig and r.is_actionable_live]
        elif target_sig == "HISTORICAL":
            rows = [r for r in rows if r.signal in ("BUY", "SELL") and not r.is_actionable_live]
        else:
            rows = [r for r in rows if r.signal == target_sig]

    sorted_rows = _sort_rows(rows, sort)
    stale_warning = (sess_date != today_ist()) or (counts.stale > 0 and counts.stale >= max(1, counts.total // 2))
    if stale_warning and not any("stale" in w.lower() for w in warnings):
        warnings.append(
            "Market data is stale or outside live NSE hours. Yahoo Finance intraday feeds are not guaranteed real-time."
        )

    return ScannerResponse(
        session_date=sess_date,
        timeframe=timeframe,
        universe=universe,
        sort=sort,
        last_updated=ensure_ist(last_updated) if last_updated else None,
        last_fetch_time=ensure_ist(eff_fetch) if eff_fetch else None,
        last_candle_time=completed_candle_ts,
        data_delay_seconds=agg_delay,
        freshness_label=agg_freshness,  # type: ignore[arg-type]
        scan_interval_seconds=env.worker_interval_seconds,
        worker_status=worker_status,
        market_status=mkt_status,
        stale_warning=stale_warning,
        warnings=warnings,
        counts=counts,
        price_range=(eff_min, eff_max),
        rows=sorted_rows,
    )


@router.get("/stock/{symbol}", response_model=StockDetailResponse)
def get_stock_detail(
    symbol: str,
    timeframe: Timeframe = Query(default="5m"),
    db: Session = Depends(get_db),
) -> StockDetailResponse:
    clean_sym = symbol.strip().upper().replace(".NS", "")
    sess_date = _latest_session_date(db, timeframe)
    if sess_date is None:
        raise HTTPException(status_code=404, detail=f"No scanner data available yet for {clean_sym}.")

    rec = (
        db.query(ScannerStateRecord)
        .filter_by(symbol=clean_sym, timeframe=timeframe, session_date=sess_date)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Symbol '{clean_sym}' not found for {timeframe}.")

    zones = (
        db.query(FvgSetupRecord)
        .filter_by(symbol=clean_sym, timeframe=timeframe)
        .order_by(FvgSetupRecord.confirm_time.desc())
        .limit(20)
        .all()
    )
    sig = (
        db.query(ConfirmedSignalRecord)
        .filter_by(symbol=clean_sym, timeframe=timeframe, session_date=sess_date)
        .first()
    )
    sig_dict = None
    if sig is not None:
        sig_dict = {
            "signal": sig.signal,
            "direction": sig.direction,
            "breakout_time": sig.breakout_time,
            "fvg_confirm_time": sig.fvg_confirm_time,
            "retest_time": sig.retest_time,
            "reference_price": sig.reference_price,
            "stop_loss": sig.stop_loss,
            "target": sig.target,
            "risk_per_share": sig.risk_per_share,
            "ref_quantity": sig.ref_quantity,
            "rvol": sig.rvol,
            "vwap": sig.vwap,
        }

    return StockDetailResponse(
        row=_row_to_schema(rec),
        fvg_zones=[
            FvgZoneResponse(
                direction=z.direction,
                breakout_time=z.breakout_time,
                confirm_time=z.confirm_time,
                retest_time=z.retest_time,
                fvg_top=z.fvg_top,
                fvg_bottom=z.fvg_bottom,
                stop_level=z.stop_level,
                rvol=z.rvol,
                status=z.status,
                reason=z.reason,
            )
            for z in zones
        ],
        confirmed_signal=sig_dict,
        settings=load_effective_settings(db),
    )


@router.get("/chart/{symbol}", response_model=ChartResponse)
def get_stock_chart(
    symbol: str,
    timeframe: Timeframe = Query(default="5m"),
    db: Session = Depends(get_db),
    scanner: ScannerService = Depends(get_scanner_service),
) -> ChartResponse:
    clean_sym = symbol.strip().upper().replace(".NS", "")
    yahoo_sym = to_yahoo_symbol(clean_sym)
    cfg_payload = load_effective_settings(db)
    strat_cfg = to_strategy_config(cfg_payload)

    stock = db.query(StockRecord).filter_by(symbol=clean_sym).first()
    company_name = stock.company_name if stock else clean_sym

    batch = scanner.yahoo.fetch_candles_batch([yahoo_sym], timeframe=timeframe, force_refresh=False)
    df = batch.data.get(yahoo_sym)
    if df is None or df.empty:
        err = batch.errors.get(yahoo_sym) or f"No intraday candles available for {yahoo_sym}."
        return ChartResponse(
            symbol=clean_sym,
            yahoo_symbol=yahoo_sym,
            company_name=company_name,
            timeframe=timeframe,
            session_date=None,
            orb_high=None,
            orb_low=None,
            signal="WAITING",
            status_reason="NO_CANDLE_DATA",
            reference_price=None,
            stop_loss=None,
            target=None,
            ref_quantity=None,
            rvol=None,
            vwap=None,
            data_stale=True,
            warning=err,
        )

    res = evaluate_strategy(df, config=strat_cfg)
    today = today_ist()
    summary = res.summary_for_date(today) or res.latest_summary
    if summary is None:
        return ChartResponse(
            symbol=clean_sym,
            yahoo_symbol=yahoo_sym,
            company_name=company_name,
            timeframe=timeframe,
            session_date=None,
            orb_high=None,
            orb_low=None,
            signal="WAITING",
            status_reason="NO_CANDLE_DATA",
            reference_price=None,
            stop_loss=None,
            target=None,
            ref_quantity=None,
            rvol=None,
            vwap=None,
            data_stale=True,
            warning="Insufficient candle history to compute session chart.",
        )

    sess_date = summary.session_date
    sess_bars = res.bars[res.bars["timestamp"].dt.date == sess_date].copy()
    tf_min = timeframe_minutes(timeframe)

    candles: list[ChartCandle] = []
    for row in sess_bars.itertuples(index=False):
        ts = ensure_ist(row.timestamp.to_pydatetime())
        epoch = int(ts.timestamp())
        vw_val = float(row.vwap) if row.vwap == row.vwap else None
        oh_val = float(row.or_high) if (not row.in_range and row.or_high == row.or_high) else None
        ol_val = float(row.or_low) if (not row.in_range and row.or_low == row.or_low) else None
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

    is_prior = sess_date != today
    freshness_label, delay_seconds = compute_data_freshness(
        summary.last_bar_time,
        timeframe,
        stale_seconds=get_settings().stale_data_seconds,
    )
    stale = is_prior or (freshness_label != "LIVE")
    signal_mode = "HISTORICAL" if is_prior else ("LIVE" if freshness_label == "LIVE" else "STALE")
    is_actionable_live = signal_mode == "LIVE" and summary.signal in ("BUY", "SELL")
    completed_candle_ts = (
        candle_close_time_ist(summary.last_bar_time, timeframe)
        if summary.last_bar_time is not None
        else None
    )

    markers: list[ChartMarker] = []
    for ev in res.events:
        ev_ts = ensure_ist(ev.timestamp)
        if ev_ts.date() != sess_date:
            continue
        epoch = int(ev_ts.timestamp())
        if ev.event_type == "BREAKOUT_FVG":
            bull = ev.direction == "BULLISH"
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="belowBar" if bull else "aboveBar",
                    color="#f59e0b",
                    shape="circle",
                    text="FVG↑" if bull else "FVG↓",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type == "RETEST_BUY":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="belowBar",
                    color="#10b981" if is_actionable_live else "#94a3b8",
                    shape="arrowUp",
                    text="BUY" if is_actionable_live else "HIST BUY",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type == "RETEST_SELL":
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="aboveBar",
                    color="#ef4444" if is_actionable_live else "#94a3b8",
                    shape="arrowDown",
                    text="SELL" if is_actionable_live else "HIST SELL",
                    event_type=ev.event_type,
                )
            )
        elif ev.event_type in ("SETUP_REJECTED", "SETUP_EXPIRED"):
            markers.append(
                ChartMarker(
                    time=epoch,
                    position="aboveBar",
                    color="#94a3b8",
                    shape="square",
                    text="INV" if ev.event_type == "SETUP_REJECTED" else "EXP",
                    event_type=ev.event_type,
                )
            )

    last_epoch = candles[-1].time if candles else 0
    zones: list[ChartZone] = []
    for z in res.fvg_zones:
        z_conf = ensure_ist(z.fvg_confirm_time)
        if z_conf.date() != sess_date:
            continue
        z_brk = ensure_ist(z.breakout_time)
        start_ep = int((z_brk - timedelta(minutes=tf_min)).timestamp())
        if z.retest_time:
            end_ep = int(ensure_ist(z.retest_time).timestamp())
        else:
            end_ep = max(int(z_conf.timestamp()) + tf_min * 60 * 2, last_epoch)
        zones.append(
            ChartZone(
                direction=z.direction,
                start_time=start_ep,
                end_time=end_ep,
                top=round(z.top, 4),
                bottom=round(z.bottom, 4),
                status=z.status,
                reason=z.reason,
            )
        )

    warning = batch.errors.get(yahoo_sym) or batch.warning
    if is_prior and not warning:
        warning = (
            f"Showing latest completed session ({sess_date.isoformat()}); "
            "historical signals are NOT actionable live BUY/SELL signals."
        )
    elif stale and not warning:
        warning = (
            "Intraday candles are stale (Yahoo Finance is not guaranteed real-time); "
            "stale signals are NOT actionable live BUY/SELL signals."
        )

    plan = summary.risk_plan
    return ChartResponse(
        symbol=clean_sym,
        yahoo_symbol=yahoo_sym,
        company_name=company_name,
        timeframe=timeframe,
        session_date=sess_date,
        orb_high=round(summary.or_high, 4) if summary.or_high is not None else None,
        orb_low=round(summary.or_low, 4) if summary.or_low is not None else None,
        signal=summary.signal,
        signal_mode=signal_mode,  # type: ignore[arg-type]
        freshness_label=freshness_label,  # type: ignore[arg-type]
        data_delay_seconds=delay_seconds,
        is_actionable_live=is_actionable_live,
        status_reason=summary.status_reason,
        reference_price=plan.reference_price if plan else None,
        stop_loss=plan.stop_loss if plan else None,
        target=plan.target if plan else None,
        ref_quantity=plan.quantity if plan else None,
        rvol=round(summary.last_rvol, 3) if summary.last_rvol is not None else None,
        vwap=round(summary.last_vwap, 4) if summary.last_vwap is not None else None,
        last_candle_time=completed_candle_ts,
        data_stale=stale,
        warning=warning,
        candles=candles,
        markers=markers,
        zones=zones,
    )


@router.post(
    "/admin/refresh",
    response_model=RefreshResponse,
    dependencies=[Depends(require_admin_key)],
)
def admin_refresh(
    timeframe: Timeframe = Query(default="5m"),
    force: bool = Query(default=True),
    db: Session = Depends(get_db),
    scanner: ScannerService = Depends(get_scanner_service),
) -> RefreshResponse:
    summary = scanner.run_full_scan(db, timeframe=timeframe, force_refresh=force, include_discovery=True)
    return RefreshResponse(
        ok=True,
        timeframe=timeframe,
        session_date=summary.session_date,
        discovered_count=summary.discovered_count,
        scanned_count=summary.scanned_count,
        buy_count=summary.buy_count,
        sell_count=summary.sell_count,
        warnings=summary.warnings,
        duration_ms=summary.duration_ms,
    )


@router.put(
    "/admin/settings",
    response_model=SettingsPayload,
    dependencies=[Depends(require_admin_key)],
)
def admin_update_settings(
    payload: SettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> SettingsPayload:
    try:
        return update_settings(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
