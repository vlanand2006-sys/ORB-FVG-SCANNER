"""Exact Python port of TradingView Pine Script v6: 'ORB + FVG Retest (NSE)'.

Source-of-truth rules preserved verbatim:
- Timezone: Asia/Kolkata
- Opening Range: 09:15-09:30 IST (Mon-Fri), reset daily
- Entry window: 09:30-14:30 IST (Mon-Fri)
- Exit window: 15:10-15:30 IST (Mon-Fri)
- VWAP: session VWAP of hlc3 weighted by volume (reset daily)
- Volume baseline: ta.sma(volume, 20)[2] (20-bar SMA ending 2 bars before current bar)
- Volume filter: volume[1] >= volMult * avgVol (missing/invalid/zero volume rejected)
- Breakout candle is middle candle [1]; FVG confirmed on current completed candle [0]:
    bullFvg = low > high[2] and close[1] > open[1] and close[1] > orHigh and close[2] <= orHigh
    bearFvg = high < low[2] and close[1] < open[1] and close[1] < orLow and close[2] >= orLow
- Retest evaluated strictly before new-setup detection on each completed bar:
    bullish: invalidate if close < bot or (bar_index - startBar) > maxWait;
             else confirm if low <= top and close > top and close > open and (not useVwap or close > vw)
    bearish: invalidate if close > top or (bar_index - startBar) > maxWait;
             else confirm if high >= bot and close < bot and close < open and (not useVwap or close < vw)
- New setup only if setup == 0 and ready and canEnter[1] and volOk and directional VWAP on [1]
- First confirmed setup per symbol per trading day (traded flag resets daily)
- Risk plan uses informational initial capital, risk %, and reward:risk ratio
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import numpy as np
import pandas as pd

from app.strategy.risk import RiskPlan, calculate_risk_plan
from app.time_utils import (
    IST,
    ensure_ist,
    is_can_enter,
    is_exit_time,
    is_in_orb_range,
)

SignalStatus = Literal["BUY", "SELL", "WAITING", "REJECTED", "EXPIRED"]
Direction = Literal["BULLISH", "BEARISH"]


@dataclass(frozen=True)
class StrategyConfig:
    use_vwap: bool = True
    use_vol: bool = True
    vol_mult: float = 1.5
    max_wait: int = 6
    rr: float = 2.0
    risk_pct: float = 0.5
    initial_capital: float = 100000.0


@dataclass
class FvgZone:
    direction: Direction
    start_bar_index: int
    confirm_bar_index: int
    breakout_time: datetime
    fvg_confirm_time: datetime
    top: float
    bottom: float
    stop_level: float
    breakout_volume: float | None
    avg_vol_baseline: float | None
    rvol: float | None
    breakout_vwap: float | None
    status: Literal["ACTIVE", "CONFIRMED", "REJECTED", "EXPIRED"] = "ACTIVE"
    reason: str | None = None
    retest_time: datetime | None = None
    retest_bar_index: int | None = None
    retest_close: float | None = None
    retest_vwap: float | None = None


@dataclass
class StrategyEvent:
    event_type: Literal[
        "BREAKOUT_FVG",
        "SETUP_REJECTED",
        "SETUP_EXPIRED",
        "RETEST_BUY",
        "RETEST_SELL",
        "FILTER_REJECTED",
        "DAY_END",
    ]
    bar_index: int
    timestamp: datetime
    direction: Direction | None
    price: float
    detail: str
    fvg_top: float | None = None
    fvg_bottom: float | None = None
    rvol: float | None = None
    vwap: float | None = None


@dataclass
class DaySummary:
    session_date: date
    or_high: float | None = None
    or_low: float | None = None
    orb_complete: bool = False
    signal: SignalStatus = "WAITING"
    orb_breakout: Literal["BULLISH", "BEARISH", "NONE"] = "NONE"
    fvg_state: Literal["BULLISH", "BEARISH", "NONE"] = "NONE"
    retest_state: Literal["CONFIRMED", "WAITING", "FAILED", "EXPIRED", "NONE"] = "NONE"
    volume_confirm: Literal["CONFIRMED", "FAILED", "NA"] = "NA"
    status_reason: str | None = None
    active_setup_dir: int = 0  # 1, -1, 0
    active_setup_start_bar: int | None = None
    active_fvg_top: float | None = None
    active_fvg_bottom: float | None = None
    active_stop_lvl: float | None = None
    traded: bool = False
    eod_closed: bool = False
    last_bar_time: datetime | None = None
    last_close: float | None = None
    last_vwap: float | None = None
    last_rvol: float | None = None
    breakout_time: datetime | None = None
    fvg_confirm_time: datetime | None = None
    retest_time: datetime | None = None
    fvg_top: float | None = None
    fvg_bottom: float | None = None
    risk_plan: RiskPlan | None = None
    setup_count: int = 0


@dataclass
class StrategyResult:
    bars: pd.DataFrame
    fvg_zones: list[FvgZone] = field(default_factory=list)
    events: list[StrategyEvent] = field(default_factory=list)
    day_summaries: dict[date, DaySummary] = field(default_factory=dict)

    def summary_for_date(self, session_date: date) -> DaySummary | None:
        return self.day_summaries.get(session_date)

    @property
    def latest_summary(self) -> DaySummary | None:
        if not self.day_summaries:
            return None
        latest_date = max(self.day_summaries.keys())
        return self.day_summaries[latest_date]


def _is_valid_price(val: float | int | None) -> bool:
    if val is None:
        return False
    f = float(val)
    return math.isfinite(f) and f > 0.0


def _is_valid_volume(val: float | int | None) -> bool:
    if val is None:
        return False
    f = float(val)
    return math.isfinite(f) and f >= 0.0


def _safe_float(val: object) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize an OHLCV DataFrame with tz-aware Asia/Kolkata timestamps sorted ascending."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    out = df.copy()
    # Handle MultiIndex columns if passed directly from yfinance
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [str(c[0]).lower() for c in out.columns]
    else:
        out.columns = [str(c).lower() for c in out.columns]

    if "timestamp" not in out.columns:
        if "datetime" in out.columns:
            out = out.rename(columns={"datetime": "timestamp"})
        elif "date" in out.columns:
            out = out.rename(columns={"date": "timestamp"})
        elif isinstance(out.index, pd.DatetimeIndex):
            out = out.reset_index().rename(columns={out.index.name or "index": "timestamp"})
        else:
            raise ValueError("DataFrame must contain a timestamp column or DatetimeIndex.")

    required = ("timestamp", "open", "high", "low", "close", "volume")
    missing = [col for col in required if col not in out.columns]
    if missing:
        raise ValueError(f"DataFrame is missing required OHLCV columns: {missing}")

    out = out[list(required)].copy()
    ts = pd.to_datetime(out["timestamp"], errors="coerce")
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(IST)
    else:
        ts = ts.dt.tz_convert(IST)
    out["timestamp"] = ts

    for col in ("open", "high", "low", "close", "volume"):
        out[col] = pd.to_numeric(out[col], errors="coerce")

    out = out.dropna(subset=["timestamp"]).drop_duplicates(subset=["timestamp"], keep="last")
    out = out.sort_values("timestamp", ascending=True).reset_index(drop=True)
    return out


def compute_session_vwap(df: pd.DataFrame) -> np.ndarray:
    """Compute session VWAP using hlc3 and volume, resetting on each IST trading day."""
    n = len(df)
    vwap = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return vwap

    dates = df["timestamp"].dt.date.to_numpy()
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = df["volume"].to_numpy(dtype=np.float64)

    cum_pv = 0.0
    cum_vol = 0.0
    prev_date = None

    for i in range(n):
        cur_date = dates[i]
        if cur_date != prev_date:
            cum_pv = 0.0
            cum_vol = 0.0
            prev_date = cur_date

        h, l, c, v = highs[i], lows[i], closes[i], vols[i]
        if _is_valid_price(h) and _is_valid_price(l) and _is_valid_price(c) and _is_valid_volume(v) and v > 0:
            hlc3 = (h + l + c) / 3.0
            cum_pv += hlc3 * v
            cum_vol += v

        if cum_vol > 0.0:
            vwap[i] = cum_pv / cum_vol

    return vwap


def compute_avg_vol_lag2(volumes: np.ndarray, window: int = 20, lag: int = 2) -> np.ndarray:
    """Compute exact Pine Script equivalent of: ta.sma(volume, 20)[2].

    At index i, returns the arithmetic mean of volumes[i - lag - window + 1 : i - lag + 1].
    If any volume in that 20-bar window is NaN or negative, result is NaN.
    """
    n = len(volumes)
    out = np.full(n, np.nan, dtype=np.float64)
    clean_vol = np.where(np.isfinite(volumes) & (volumes >= 0.0), volumes, np.nan)
    sma = pd.Series(clean_vol).rolling(window=window, min_periods=window).mean().to_numpy(dtype=np.float64)
    if n > lag:
        out[lag:] = sma[: n - lag]
    return out


def evaluate_strategy(df: pd.DataFrame, config: StrategyConfig | None = None) -> StrategyResult:
    """Run the exact ORB + FVG Retest (NSE) strategy across completed OHLCV candles."""
    cfg = config or StrategyConfig()
    bars = normalize_ohlcv(df)

    if bars.empty:
        return StrategyResult(bars=bars)

    n = len(bars)
    timestamps = [ensure_ist(ts.to_pydatetime()) for ts in bars["timestamp"]]
    dates = [ts.date() for ts in timestamps]

    opens = bars["open"].to_numpy(dtype=np.float64)
    highs = bars["high"].to_numpy(dtype=np.float64)
    lows = bars["low"].to_numpy(dtype=np.float64)
    closes = bars["close"].to_numpy(dtype=np.float64)
    volumes = bars["volume"].to_numpy(dtype=np.float64)

    vwap_arr = compute_session_vwap(bars)
    avg_vol_arr = compute_avg_vol_lag2(volumes, window=20, lag=2)

    in_range_arr = np.array([is_in_orb_range(ts) for ts in timestamps], dtype=bool)
    can_enter_arr = np.array([is_can_enter(ts) for ts in timestamps], dtype=bool)
    exit_time_arr = np.array([is_exit_time(ts) for ts in timestamps], dtype=bool)

    or_high_col = np.full(n, np.nan, dtype=np.float64)
    or_low_col = np.full(n, np.nan, dtype=np.float64)
    rvol_col = np.full(n, np.nan, dtype=np.float64)
    setup_col = np.zeros(n, dtype=np.int32)
    signal_col: list[str | None] = [None] * n

    fvg_zones: list[FvgZone] = []
    events: list[StrategyEvent] = []
    day_summaries: dict[date, DaySummary] = {}

    # Pine Script var state
    or_high = math.nan
    or_low = math.nan
    top = math.nan
    bot = math.nan
    stop_lvl = math.nan
    setup = 0
    start_bar = 0
    traded = False
    active_zone: FvgZone | None = None
    prev_date: date | None = None

    for i in range(n):
        ts = timestamps[i]
        cur_date = dates[i]

        # if timeframe.change("D")
        if prev_date is None or cur_date != prev_date:
            or_high = math.nan
            or_low = math.nan
            top = math.nan
            bot = math.nan
            stop_lvl = math.nan
            setup = 0
            start_bar = 0
            traded = False
            active_zone = None
            prev_date = cur_date
            day_summaries[cur_date] = DaySummary(session_date=cur_date)

        summary = day_summaries[cur_date]
        o, h, l, c, v = opens[i], highs[i], lows[i], closes[i], volumes[i]
        vw = vwap_arr[i]
        avg_v = avg_vol_arr[i]
        valid_ohlc = _is_valid_price(o) and _is_valid_price(h) and _is_valid_price(l) and _is_valid_price(c)

        # if inRange
        if in_range_arr[i] and _is_valid_price(h) and _is_valid_price(l):
            or_high = h if math.isnan(or_high) else max(or_high, h)
            or_low = l if math.isnan(or_low) else min(or_low, l)
        elif not in_range_arr[i] and not math.isnan(or_high) and not math.isnan(or_low):
            summary.orb_complete = True

        or_high_col[i] = or_high
        or_low_col[i] = or_low
        summary.or_high = _safe_float(or_high)
        summary.or_low = _safe_float(or_low)
        summary.last_bar_time = ts
        summary.last_close = _safe_float(c)
        summary.last_vwap = _safe_float(vw)

        # Volume filter compares breakout candle volume[1] vs volMult * ta.sma(volume, 20)[2]
        rvol = math.nan
        vol_ok = False
        if i >= 1:
            v_brk = volumes[i - 1]
            if _is_valid_volume(v_brk) and v_brk > 0 and math.isfinite(avg_v) and avg_v > 0:
                rvol = v_brk / avg_v
                rvol_col[i] = rvol
            if not cfg.use_vol:
                # Even with use_vol=False, still compute rvol when available
                vol_ok = True
            else:
                vol_ok = (
                    _is_valid_volume(v_brk)
                    and v_brk > 0
                    and math.isfinite(avg_v)
                    and avg_v > 0
                    and v_brk >= cfg.vol_mult * avg_v
                )

        # ready = canEnter and not traded and barstate.isconfirmed
        ready = bool(can_enter_arr[i]) and (not traded) and valid_ohlc

        # bullFvg / bearFvg require i >= 2 and valid OHLC on [0], [1], [2] and defined OR levels
        bull_fvg = False
        bear_fvg = False
        if i >= 2 and valid_ohlc:
            o1, h1, l1, c1 = opens[i - 1], highs[i - 1], lows[i - 1], closes[i - 1]
            h2, l2, c2 = highs[i - 2], lows[i - 2], closes[i - 2]
            prev_valid = (
                _is_valid_price(o1)
                and _is_valid_price(h1)
                and _is_valid_price(l1)
                and _is_valid_price(c1)
                and _is_valid_price(h2)
                and _is_valid_price(l2)
                and _is_valid_price(c2)
            )
            if prev_valid and not math.isnan(or_high) and not math.isnan(or_low):
                bull_fvg = (l > h2) and (c1 > o1) and (c1 > or_high) and (c2 <= or_high)
                bear_fvg = (h < l2) and (c1 < o1) and (c1 < or_low) and (c2 >= or_low)

        go_long = False
        go_short = False

        # Step 1: Retest of the gap (exact Pine order)
        if setup == 1 and ready and i > start_bar:
            if c < bot:
                setup = 0
                if active_zone is not None:
                    active_zone.status = "REJECTED"
                    active_zone.reason = "FVG_INVALIDATED"
                summary.retest_state = "FAILED"
                summary.fvg_state = "NONE"
                summary.status_reason = "FVG_INVALIDATED"
                if not traded:
                    summary.signal = "REJECTED"
                events.append(
                    StrategyEvent(
                        event_type="SETUP_REJECTED",
                        bar_index=i,
                        timestamp=ts,
                        direction="BULLISH",
                        price=float(c),
                        detail="Bullish FVG invalidated (close below FVG bottom)",
                        fvg_top=_safe_float(top),
                        fvg_bottom=_safe_float(bot),
                        vwap=_safe_float(vw),
                    )
                )
                active_zone = None
            elif (i - start_bar) > cfg.max_wait:
                setup = 0
                if active_zone is not None:
                    active_zone.status = "EXPIRED"
                    active_zone.reason = "RETEST_WINDOW_EXPIRED"
                summary.retest_state = "EXPIRED"
                summary.fvg_state = "NONE"
                summary.status_reason = "RETEST_WINDOW_EXPIRED"
                if not traded:
                    summary.signal = "EXPIRED"
                events.append(
                    StrategyEvent(
                        event_type="SETUP_EXPIRED",
                        bar_index=i,
                        timestamp=ts,
                        direction="BULLISH",
                        price=float(c),
                        detail=f"Bullish FVG expired after >{cfg.max_wait} candles",
                        fvg_top=_safe_float(top),
                        fvg_bottom=_safe_float(bot),
                        vwap=_safe_float(vw),
                    )
                )
                active_zone = None
            else:
                vwap_ok = (not cfg.use_vwap) or (math.isfinite(vw) and c > vw)
                if l <= top and c > top and c > o and vwap_ok:
                    go_long = True
        elif setup == -1 and ready and i > start_bar:
            if c > top:
                setup = 0
                if active_zone is not None:
                    active_zone.status = "REJECTED"
                    active_zone.reason = "FVG_INVALIDATED"
                summary.retest_state = "FAILED"
                summary.fvg_state = "NONE"
                summary.status_reason = "FVG_INVALIDATED"
                if not traded:
                    summary.signal = "REJECTED"
                events.append(
                    StrategyEvent(
                        event_type="SETUP_REJECTED",
                        bar_index=i,
                        timestamp=ts,
                        direction="BEARISH",
                        price=float(c),
                        detail="Bearish FVG invalidated (close above FVG top)",
                        fvg_top=_safe_float(top),
                        fvg_bottom=_safe_float(bot),
                        vwap=_safe_float(vw),
                    )
                )
                active_zone = None
            elif (i - start_bar) > cfg.max_wait:
                setup = 0
                if active_zone is not None:
                    active_zone.status = "EXPIRED"
                    active_zone.reason = "RETEST_WINDOW_EXPIRED"
                summary.retest_state = "EXPIRED"
                summary.fvg_state = "NONE"
                summary.status_reason = "RETEST_WINDOW_EXPIRED"
                if not traded:
                    summary.signal = "EXPIRED"
                events.append(
                    StrategyEvent(
                        event_type="SETUP_EXPIRED",
                        bar_index=i,
                        timestamp=ts,
                        direction="BEARISH",
                        price=float(c),
                        detail=f"Bearish FVG expired after >{cfg.max_wait} candles",
                        fvg_top=_safe_float(top),
                        fvg_bottom=_safe_float(bot),
                        vwap=_safe_float(vw),
                    )
                )
                active_zone = None
            else:
                vwap_ok = (not cfg.use_vwap) or (math.isfinite(vw) and c < vw)
                if h >= bot and c < bot and c < o and vwap_ok:
                    go_short = True

        # Step 2: New breakout with FVG (exact Pine order — runs even if setup became 0 above)
        if setup == 0 and ready and i >= 1 and bool(can_enter_arr[i - 1]):
            c1 = closes[i - 1]
            vw1 = vwap_arr[i - 1]
            if bull_fvg or bear_fvg:
                brk_dir: Direction = "BULLISH" if bull_fvg else "BEARISH"
                if not vol_ok:
                    # Does NOT mutate setup; record metadata only if no prior setup exists
                    reason = "MISSING_OR_INVALID_VOLUME" if math.isnan(rvol) else "LOW_VOLUME"
                    events.append(
                        StrategyEvent(
                            event_type="FILTER_REJECTED",
                            bar_index=i,
                            timestamp=ts,
                            direction=brk_dir,
                            price=float(c1),
                            detail=f"{brk_dir} ORB+FVG rejected by volume filter ({reason})",
                            fvg_top=_safe_float(l if bull_fvg else lows[i - 2]),
                            fvg_bottom=_safe_float(highs[i - 2] if bull_fvg else h),
                            rvol=_safe_float(rvol),
                            vwap=_safe_float(vw1),
                        )
                    )
                    if summary.signal == "WAITING" and summary.setup_count == 0:
                        summary.orb_breakout = brk_dir
                        summary.fvg_state = brk_dir
                        summary.volume_confirm = "FAILED"
                        summary.retest_state = "NONE"
                        summary.signal = "REJECTED"
                        summary.status_reason = reason
                        summary.breakout_time = timestamps[i - 1]
                        summary.fvg_confirm_time = ts
                        summary.fvg_top = _safe_float(l if bull_fvg else lows[i - 2])
                        summary.fvg_bottom = _safe_float(highs[i - 2] if bull_fvg else h)
                        summary.last_rvol = _safe_float(rvol)
                else:
                    bull_vwap_ok = (not cfg.use_vwap) or (math.isfinite(vw1) and c1 > vw1)
                    bear_vwap_ok = (not cfg.use_vwap) or (math.isfinite(vw1) and c1 < vw1)
                    if bull_fvg and bull_vwap_ok:
                        setup = 1
                        top = float(l)
                        bot = float(highs[i - 2])
                        stop_lvl = float(min(l, lows[i - 1], lows[i - 2]))
                        start_bar = i
                        active_zone = FvgZone(
                            direction="BULLISH",
                            start_bar_index=i - 2,
                            confirm_bar_index=i,
                            breakout_time=timestamps[i - 1],
                            fvg_confirm_time=ts,
                            top=top,
                            bottom=bot,
                            stop_level=stop_lvl,
                            breakout_volume=_safe_float(volumes[i - 1]),
                            avg_vol_baseline=_safe_float(avg_v),
                            rvol=_safe_float(rvol),
                            breakout_vwap=_safe_float(vw1),
                        )
                        fvg_zones.append(active_zone)
                        summary.setup_count += 1
                        summary.orb_breakout = "BULLISH"
                        summary.fvg_state = "BULLISH"
                        summary.volume_confirm = "CONFIRMED" if cfg.use_vol else "NA"
                        summary.retest_state = "WAITING"
                        summary.signal = "WAITING"
                        summary.status_reason = "AWAITING_RETEST"
                        summary.breakout_time = timestamps[i - 1]
                        summary.fvg_confirm_time = ts
                        summary.fvg_top = top
                        summary.fvg_bottom = bot
                        summary.last_rvol = _safe_float(rvol)
                        events.append(
                            StrategyEvent(
                                event_type="BREAKOUT_FVG",
                                bar_index=i,
                                timestamp=ts,
                                direction="BULLISH",
                                price=float(c1),
                                detail="Bullish ORB breakout + FVG confirmed",
                                fvg_top=top,
                                fvg_bottom=bot,
                                rvol=_safe_float(rvol),
                                vwap=_safe_float(vw1),
                            )
                        )
                    elif bear_fvg and bear_vwap_ok:
                        setup = -1
                        top = float(lows[i - 2])
                        bot = float(h)
                        stop_lvl = float(max(h, highs[i - 1], highs[i - 2]))
                        start_bar = i
                        active_zone = FvgZone(
                            direction="BEARISH",
                            start_bar_index=i - 2,
                            confirm_bar_index=i,
                            breakout_time=timestamps[i - 1],
                            fvg_confirm_time=ts,
                            top=top,
                            bottom=bot,
                            stop_level=stop_lvl,
                            breakout_volume=_safe_float(volumes[i - 1]),
                            avg_vol_baseline=_safe_float(avg_v),
                            rvol=_safe_float(rvol),
                            breakout_vwap=_safe_float(vw1),
                        )
                        fvg_zones.append(active_zone)
                        summary.setup_count += 1
                        summary.orb_breakout = "BEARISH"
                        summary.fvg_state = "BEARISH"
                        summary.volume_confirm = "CONFIRMED" if cfg.use_vol else "NA"
                        summary.retest_state = "WAITING"
                        summary.signal = "WAITING"
                        summary.status_reason = "AWAITING_RETEST"
                        summary.breakout_time = timestamps[i - 1]
                        summary.fvg_confirm_time = ts
                        summary.fvg_top = top
                        summary.fvg_bottom = bot
                        summary.last_rvol = _safe_float(rvol)
                        events.append(
                            StrategyEvent(
                                event_type="BREAKOUT_FVG",
                                bar_index=i,
                                timestamp=ts,
                                direction="BEARISH",
                                price=float(c1),
                                detail="Bearish ORB breakout + FVG confirmed",
                                fvg_top=top,
                                fvg_bottom=bot,
                                rvol=_safe_float(rvol),
                                vwap=_safe_float(vw1),
                            )
                        )
                    else:
                        events.append(
                            StrategyEvent(
                                event_type="FILTER_REJECTED",
                                bar_index=i,
                                timestamp=ts,
                                direction=brk_dir,
                                price=float(c1),
                                detail=f"{brk_dir} ORB+FVG rejected by VWAP filter on breakout candle",
                                fvg_top=_safe_float(l if bull_fvg else lows[i - 2]),
                                fvg_bottom=_safe_float(highs[i - 2] if bull_fvg else h),
                                rvol=_safe_float(rvol),
                                vwap=_safe_float(vw1),
                            )
                        )
                        if summary.signal == "WAITING" and summary.setup_count == 0:
                            summary.orb_breakout = brk_dir
                            summary.fvg_state = brk_dir
                            summary.volume_confirm = "CONFIRMED" if cfg.use_vol else "NA"
                            summary.retest_state = "NONE"
                            summary.signal = "REJECTED"
                            summary.status_reason = "VWAP_FILTER"
                            summary.breakout_time = timestamps[i - 1]
                            summary.fvg_confirm_time = ts
                            summary.fvg_top = _safe_float(l if bull_fvg else lows[i - 2])
                            summary.fvg_bottom = _safe_float(highs[i - 2] if bull_fvg else h)
                            summary.last_rvol = _safe_float(rvol)

        # Step 3: Entry signal on confirmed retest candle
        if (go_long or go_short) and not traded:
            side: Literal["BUY", "SELL"] = "BUY" if go_long else "SELL"
            plan = calculate_risk_plan(
                side=side,
                close_price=float(c),
                stop_lvl=float(stop_lvl),
                confirm_low=float(l),
                confirm_high=float(h),
                initial_capital=cfg.initial_capital,
                risk_pct=cfg.risk_pct,
                rr=cfg.rr,
            )
            if plan is not None:
                traded = True
                setup = 0
                signal_col[i] = side
                if active_zone is not None:
                    active_zone.status = "CONFIRMED"
                    active_zone.reason = "RETEST_CONFIRMED"
                    active_zone.retest_time = ts
                    active_zone.retest_bar_index = i
                    active_zone.retest_close = float(c)
                    active_zone.retest_vwap = _safe_float(vw)
                    summary.last_rvol = active_zone.rvol
                summary.traded = True
                summary.signal = side
                summary.retest_state = "CONFIRMED"
                summary.status_reason = "RETEST_CONFIRMED"
                summary.retest_time = ts
                summary.risk_plan = plan
                events.append(
                    StrategyEvent(
                        event_type="RETEST_BUY" if go_long else "RETEST_SELL",
                        bar_index=i,
                        timestamp=ts,
                        direction="BULLISH" if go_long else "BEARISH",
                        price=float(c),
                        detail=f"{side} confirmed on FVG retest (SL={plan.stop_loss}, TP={plan.target}, Qty={plan.quantity})",
                        fvg_top=_safe_float(top),
                        fvg_bottom=_safe_float(bot),
                        rvol=active_zone.rvol if active_zone else None,
                        vwap=_safe_float(vw),
                    )
                )
                active_zone = None

        # Step 4: Day end exit marker (informational only; does not alter confirmed daily signal)
        if exit_time_arr[i] and not summary.eod_closed:
            summary.eod_closed = True
            if traded:
                events.append(
                    StrategyEvent(
                        event_type="DAY_END",
                        bar_index=i,
                        timestamp=ts,
                        direction=None,
                        price=float(c) if _is_valid_price(c) else 0.0,
                        detail="Day end window (15:10-15:30 IST)",
                    )
                )

        setup_col[i] = setup
        summary.active_setup_dir = setup
        summary.active_setup_start_bar = start_bar if setup != 0 else None
        summary.active_fvg_top = _safe_float(top) if setup != 0 else None
        summary.active_fvg_bottom = _safe_float(bot) if setup != 0 else None
        summary.active_stop_lvl = _safe_float(stop_lvl) if setup != 0 else None

    bars["or_high"] = or_high_col
    bars["or_low"] = or_low_col
    bars["vwap"] = vwap_arr
    bars["avg_vol_lag2"] = avg_vol_arr
    bars["rvol"] = rvol_col
    bars["in_range"] = in_range_arr
    bars["can_enter"] = can_enter_arr
    bars["exit_time"] = exit_time_arr
    bars["setup"] = setup_col
    bars["signal"] = signal_col

    return StrategyResult(
        bars=bars,
        fvg_zones=fvg_zones,
        events=events,
        day_summaries=day_summaries,
    )
