"""Scanner orchestration service: discovery -> candles -> strategy -> idempotent DB sync."""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    CandleRecord,
    ConfirmedSignalRecord,
    FvgSetupRecord,
    OrbLevelRecord,
    ScannerStateRecord,
    StockRecord,
)
from app.providers.moneycontrol import DiscoveryResult, MoneycontrolProvider
from app.providers.universe import UniverseProvider
from app.providers.yahoo import YahooFinanceProvider
from app.services.settings_service import load_effective_settings, to_strategy_config
from app.strategy.engine import DaySummary, FvgZone, StrategyResult, evaluate_strategy
from app.time_utils import compute_data_freshness, ensure_ist, now_ist, today_ist

logger = logging.getLogger(__name__)


def _clean_num(val: object) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


@dataclass
class ScanSummary:
    session_date: date
    timeframe: str
    discovered_count: int = 0
    scanned_count: int = 0
    buy_count: int = 0
    sell_count: int = 0
    warnings: list[str] = field(default_factory=list)
    duration_ms: int = 0


class ScannerService:
    def __init__(
        self,
        moneycontrol: MoneycontrolProvider | None = None,
        universe: UniverseProvider | None = None,
        yahoo: YahooFinanceProvider | None = None,
    ) -> None:
        cfg = get_settings()
        self.moneycontrol = moneycontrol or MoneycontrolProvider(
            url=cfg.moneycontrol_url,
            cache_seconds=cfg.discovery_cache_seconds,
        )
        self.universe = universe or UniverseProvider(
            nifty500_url=cfg.nifty500_csv_url,
            nifty100_url=cfg.nifty100_csv_url,
            cache_seconds=cfg.universe_cache_seconds,
        )
        self.yahoo = yahoo or YahooFinanceProvider(
            cache_seconds=cfg.candle_cache_seconds,
            batch_size=cfg.yahoo_batch_size,
        )
        self.stale_data_seconds = cfg.stale_data_seconds

    def run_discovery_and_sync(self, db: Session, force_refresh: bool = False) -> tuple[DiscoveryResult, list[str]]:
        """Fetch Moneycontrol Volume Shockers, tag NIFTY 500/100, and merge into cumulative watchlist."""
        warnings: list[str] = []
        sess_date = today_ist()
        now = now_ist()

        uni = self.universe.get_snapshot(force_refresh=False)
        if uni.warning:
            warnings.append(uni.warning)

        disc = self.moneycontrol.fetch_volume_shockers(force_refresh=force_refresh)
        if disc.warning:
            warnings.append(disc.warning)
        if disc.error:
            warnings.append(disc.error)

        if not disc.stocks:
            return disc, warnings

        # Mark previously seen today stocks as no longer in current source snapshot (never delete active setups!)
        existing_today = (
            db.query(StockRecord)
            .filter(StockRecord.session_date == sess_date)
            .all()
        )
        existing_map = {rec.symbol: rec for rec in existing_today}
        for rec in existing_today:
            rec.in_current_source = False

        # Upsert current Moneycontrol discoveries preserving exact ranking
        for item in disc.stocks:
            in_n500 = item.symbol in uni.nifty500 if uni.is_loaded else (item.source_index == "NIFTY 500")
            in_n100 = item.symbol in uni.nifty100 if uni.is_loaded else False
            company_name = item.company_name or uni.company_names.get(item.symbol, item.symbol)

            rec = existing_map.get(item.symbol) or db.query(StockRecord).filter(StockRecord.symbol == item.symbol).first()
            if rec is None:
                rec = StockRecord(
                    symbol=item.symbol,
                    yahoo_symbol=item.yahoo_symbol,
                    company_name=company_name,
                    price=item.price,
                    pct_change=item.pct_change,
                    volume=item.volume,
                    volume_multiple=item.volume_multiple,
                    avg_volume=item.avg_volume,
                    mc_rank=item.rank,
                    in_current_source=True,
                    in_nifty500=in_n500,
                    in_nifty100=in_n100,
                    session_date=sess_date,
                    source_timestamp=item.source_timestamp,
                    first_seen_at=now,
                    last_seen_at=now,
                )
                db.add(rec)
            else:
                if rec.session_date != sess_date:
                    rec.first_seen_at = now
                rec.yahoo_symbol = item.yahoo_symbol
                rec.company_name = company_name
                rec.price = item.price
                rec.pct_change = item.pct_change
                rec.volume = item.volume
                rec.volume_multiple = item.volume_multiple
                rec.avg_volume = item.avg_volume
                rec.mc_rank = item.rank
                rec.in_current_source = True
                rec.in_nifty500 = in_n500
                rec.in_nifty100 = in_n100
                rec.session_date = sess_date
                rec.source_timestamp = item.source_timestamp
                rec.last_seen_at = now

        db.commit()
        return disc, warnings

    def persist_symbol_result(
        self,
        db: Session,
        stock: StockRecord,
        timeframe: str,
        df: pd.DataFrame,
        result: StrategyResult,
        session_date: date,
        data_error: str | None = None,
    ) -> ScannerStateRecord:
        """Persist candles, ORB levels, FVG setups, scanner state, and unique confirmed signal."""
        now = now_ist()
        target_summary: DaySummary | None = result.summary_for_date(session_date)
        effective_date = session_date
        if target_summary is None and result.latest_summary is not None:
            # Market might be closed / weekend / before 09:15: show latest completed session clearly marked stale!
            target_summary = result.latest_summary
            effective_date = target_summary.session_date

        # Upsert candles only for the effective session date (idempotent via unique constraint)
        if not result.bars.empty:
            bars_eff = result.bars[result.bars["timestamp"].dt.date == effective_date]
            existing_ts = {
                ensure_ist(ts)
                for (ts,) in db.query(CandleRecord.timestamp)
                .filter(
                    CandleRecord.symbol == stock.symbol,
                    CandleRecord.timeframe == timeframe,
                    CandleRecord.session_date == effective_date,
                )
                .all()
            }
            new_candles: list[CandleRecord] = []
            for row in bars_eff.itertuples(index=False):
                bar_ts = ensure_ist(row.timestamp.to_pydatetime())
                if bar_ts in existing_ts:
                    continue
                new_candles.append(
                    CandleRecord(
                        symbol=stock.symbol,
                        timeframe=timeframe,
                        session_date=effective_date,
                        timestamp=bar_ts,
                        open=float(row.open),
                        high=float(row.high),
                        low=float(row.low),
                        close=float(row.close),
                        volume=_clean_num(row.volume),
                        vwap=_clean_num(row.vwap),
                    )
                )
            if new_candles:
                db.add_all(new_candles)

        # Upsert ORB levels
        if target_summary is not None:
            orb_rec = (
                db.query(OrbLevelRecord)
                .filter_by(symbol=stock.symbol, timeframe=timeframe, session_date=session_date)
                .first()
            )
            if orb_rec is None:
                orb_rec = OrbLevelRecord(
                    symbol=stock.symbol,
                    timeframe=timeframe,
                    session_date=session_date,
                    orb_high=target_summary.or_high,
                    orb_low=target_summary.or_low,
                    orb_complete=target_summary.orb_complete,
                    updated_at=now,
                )
                db.add(orb_rec)
            else:
                orb_rec.orb_high = target_summary.or_high
                orb_rec.orb_low = target_summary.or_low
                orb_rec.orb_complete = target_summary.orb_complete
                orb_rec.updated_at = now

        # Upsert FVG setups belonging to the effective session date
        zones_for_day: list[FvgZone] = [
            z for z in result.fvg_zones if ensure_ist(z.fvg_confirm_time).date() == effective_date
        ]
        for z in zones_for_day:
            confirm_ts = ensure_ist(z.fvg_confirm_time)
            existing_zone = (
                db.query(FvgSetupRecord)
                .filter_by(
                    symbol=stock.symbol,
                    timeframe=timeframe,
                    session_date=effective_date,
                    confirm_time=confirm_ts,
                    direction=z.direction,
                )
                .first()
            )
            if existing_zone is None:
                db.add(
                    FvgSetupRecord(
                        symbol=stock.symbol,
                        timeframe=timeframe,
                        session_date=effective_date,
                        direction=z.direction,
                        breakout_time=ensure_ist(z.breakout_time),
                        confirm_time=confirm_ts,
                        retest_time=ensure_ist(z.retest_time) if z.retest_time else None,
                        fvg_top=z.top,
                        fvg_bottom=z.bottom,
                        stop_level=z.stop_level,
                        breakout_volume=z.breakout_volume,
                        avg_vol_baseline=z.avg_vol_baseline,
                        rvol=z.rvol,
                        breakout_vwap=z.breakout_vwap,
                        retest_close=z.retest_close,
                        retest_vwap=z.retest_vwap,
                        status=z.status,
                        reason=z.reason,
                        updated_at=now,
                    )
                )
            else:
                existing_zone.retest_time = ensure_ist(z.retest_time) if z.retest_time else None
                existing_zone.retest_close = z.retest_close
                existing_zone.retest_vwap = z.retest_vwap
                existing_zone.status = z.status
                existing_zone.reason = z.reason
                existing_zone.updated_at = now

        # Determine staleness BEFORE persisting confirmed signals so stale/delayed/historical bars never become live signals
        last_candle_ts = target_summary.last_bar_time if target_summary else None
        is_prior_session = effective_date != session_date
        freshness_label, _delay_secs = compute_data_freshness(
            last_candle_ts,
            timeframe,
            stale_seconds=self.stale_data_seconds,
        )
        is_stale = is_prior_session or (freshness_label != "LIVE")
        effective_error = data_error
        if is_prior_session and not effective_error:
            effective_error = f"Showing latest completed NSE session ({effective_date.isoformat()}); no candles for today yet."
        elif freshness_label == "DELAYED" and not effective_error:
            effective_error = "Market data is DELAYED; not generating actionable live BUY/SELL signals."

        # Strict duplicate signal prevention: keep ONLY the first confirmed LIVE signal per day!
        if (
            target_summary is not None
            and target_summary.traded
            and target_summary.risk_plan is not None
            and not is_prior_session
            and not is_stale
        ):
            existing_sig = (
                db.query(ConfirmedSignalRecord)
                .filter_by(symbol=stock.symbol, timeframe=timeframe, session_date=session_date)
                .first()
            )
            if existing_sig is None and target_summary.retest_time is not None:
                plan = target_summary.risk_plan
                db.add(
                    ConfirmedSignalRecord(
                        symbol=stock.symbol,
                        timeframe=timeframe,
                        session_date=session_date,
                        signal=plan.side,
                        direction="BULLISH" if plan.side == "BUY" else "BEARISH",
                        breakout_time=ensure_ist(target_summary.breakout_time) if target_summary.breakout_time else None,
                        fvg_confirm_time=ensure_ist(target_summary.fvg_confirm_time) if target_summary.fvg_confirm_time else None,
                        retest_time=ensure_ist(target_summary.retest_time),
                        reference_price=plan.reference_price,
                        stop_loss=plan.stop_loss,
                        target=plan.target,
                        risk_per_share=plan.risk_per_share,
                        ref_quantity=plan.quantity,
                        fvg_top=target_summary.fvg_top,
                        fvg_bottom=target_summary.fvg_bottom,
                        rvol=target_summary.last_rvol,
                        vwap=target_summary.last_vwap,
                        created_at=now,
                    )
                )

        # Upsert ScannerStateRecord (preserves active setup across worker restarts)
        state = (
            db.query(ScannerStateRecord)
            .filter_by(symbol=stock.symbol, timeframe=timeframe, session_date=session_date)
            .first()
        )
        if state is None:
            state = ScannerStateRecord(
                symbol=stock.symbol,
                timeframe=timeframe,
                session_date=session_date,
            )
            db.add(state)

        state.company_name = stock.company_name
        state.mc_rank = stock.mc_rank
        state.price = (
            target_summary.last_close
            if (target_summary and target_summary.last_close is not None and not is_prior_session)
            else (stock.price if stock.price is not None else (target_summary.last_close if target_summary else None))
        )
        state.pct_change = stock.pct_change
        state.volume = stock.volume
        state.volume_multiple = stock.volume_multiple
        state.in_current_source = stock.in_current_source
        state.in_nifty500 = stock.in_nifty500
        state.in_nifty100 = stock.in_nifty100

        if target_summary is not None:
            state.orb_high = target_summary.or_high
            state.orb_low = target_summary.or_low
            state.orb_complete = target_summary.orb_complete
            state.orb_breakout = target_summary.orb_breakout
            state.fvg_state = target_summary.fvg_state
            state.retest_state = target_summary.retest_state
            state.volume_confirm = target_summary.volume_confirm
            state.signal = target_summary.signal
            state.status_reason = target_summary.status_reason
            state.active_setup_dir = target_summary.active_setup_dir
            state.active_setup_start_bar = target_summary.active_setup_start_bar
            state.active_fvg_top = target_summary.active_fvg_top
            state.active_fvg_bottom = target_summary.active_fvg_bottom
            state.active_stop_lvl = target_summary.active_stop_lvl
            state.traded = target_summary.traded
            state.eod_closed = target_summary.eod_closed
            state.breakout_time = target_summary.breakout_time
            state.fvg_confirm_time = target_summary.fvg_confirm_time
            state.retest_time = target_summary.retest_time
            state.fvg_top = target_summary.fvg_top
            state.fvg_bottom = target_summary.fvg_bottom
            state.rvol = target_summary.last_rvol
            state.vwap = target_summary.last_vwap
            if target_summary.risk_plan is not None:
                state.reference_price = target_summary.risk_plan.reference_price
                state.stop_loss = target_summary.risk_plan.stop_loss
                state.target = target_summary.risk_plan.target
                state.ref_quantity = target_summary.risk_plan.quantity
            else:
                state.reference_price = None
                state.stop_loss = None
                state.target = None
                state.ref_quantity = None
            state.last_candle_time = last_candle_ts
        else:
            state.signal = "WAITING"
            state.status_reason = "NO_CANDLE_DATA"
            state.last_candle_time = None

        state.data_stale = is_stale
        state.data_error = effective_error
        state.updated_at = now
        return state

    def run_full_scan(
        self,
        db: Session,
        timeframe: str | None = None,
        force_refresh: bool = False,
        include_discovery: bool = True,
    ) -> ScanSummary:
        """Execute a complete discovery + candle update + strategy evaluation + DB commit cycle."""
        t0 = time.monotonic()
        sess_date = today_ist()
        settings_payload = load_effective_settings(db)
        tf = timeframe or settings_payload.default_timeframe
        strategy_cfg = to_strategy_config(settings_payload)
        summary = ScanSummary(session_date=sess_date, timeframe=tf)

        if include_discovery:
            disc, disc_warnings = self.run_discovery_and_sync(db, force_refresh=force_refresh)
            summary.discovered_count = len(disc.stocks)
            summary.warnings.extend(disc_warnings)

        # Fetch cumulative watchlist for today (includes stocks that left Moneycontrol but may have active setups)
        all_stocks = (
            db.query(StockRecord)
            .filter(StockRecord.session_date == sess_date)
            .order_by(StockRecord.mc_rank.asc().nulls_last(), StockRecord.symbol.asc())
            .all()
        )
        if not all_stocks:
            # Also try any previously persisted stocks if discovery returned empty
            all_stocks = db.query(StockRecord).order_by(StockRecord.mc_rank.asc().nulls_last()).limit(100).all()
            if all_stocks:
                summary.warnings.append("Using previously stored stock watchlist because discovery returned no fresh stocks.")

        # Apply configurable price filter while always keeping stocks with active/confirmed setups today
        active_symbols = {
            sym
            for (sym,) in db.query(ScannerStateRecord.symbol)
            .filter(
                ScannerStateRecord.session_date == sess_date,
                ScannerStateRecord.timeframe == tf,
                (ScannerStateRecord.active_setup_dir != 0) | (ScannerStateRecord.traded.is_(True)),
            )
            .all()
        }

        eligible_stocks = [
            s
            for s in all_stocks
            if s.symbol in active_symbols
            or s.price is None
            or (settings_payload.min_price <= s.price <= settings_payload.max_price)
        ]

        if not eligible_stocks:
            summary.duration_ms = int((time.monotonic() - t0) * 1000)
            return summary

        yahoo_symbols = [s.yahoo_symbol for s in eligible_stocks]
        batch = self.yahoo.fetch_candles_batch(yahoo_symbols, timeframe=tf, force_refresh=force_refresh)
        if batch.warning:
            summary.warnings.append(batch.warning)

        for stock in eligible_stocks:
            df = batch.data.get(stock.yahoo_symbol, pd.DataFrame())
            err = batch.errors.get(stock.yahoo_symbol)
            result = evaluate_strategy(df, config=strategy_cfg)
            state = self.persist_symbol_result(
                db=db,
                stock=stock,
                timeframe=tf,
                df=df,
                result=result,
                session_date=sess_date,
                data_error=err,
            )
            summary.scanned_count += 1
            is_today_fresh = (
                not state.data_stale
                and state.last_candle_time is not None
                and ensure_ist(state.last_candle_time).date() == sess_date
            )
            if is_today_fresh:
                if state.signal == "BUY":
                    summary.buy_count += 1
                elif state.signal == "SELL":
                    summary.sell_count += 1

        db.commit()
        summary.duration_ms = int((time.monotonic() - t0) * 1000)
        return summary
