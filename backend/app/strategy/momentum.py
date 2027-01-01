"""Separate ORB Momentum Expansion strategy engine.

Does NOT modify or replace the existing ORB + FVG Retest engine (`engine.py`).
Reuses only normalized OHLCV handling, session VWAP(hlc3), and IST session windows.

Key design decisions:
- Timezone: Asia/Kolkata, completed candles only (caller filters forming bars).
- Daily ORB: 09:15-09:30 IST High/Low, reset each trading day.
- ORB breakout: first completed candle closing above ORB High (BULLISH) or below ORB Low (BEARISH).
- ATR(14): Wilder's smoothing (RMA) matching TradingView ta.atr(14).
- RVOL: current candle volume divided by the mean of the PREVIOUS 20 completed candles (`volumes[i-20:i]`).
  Missing/zero/negative volumes safely return None and fail volume confirmation.
- Close location:
    Bullish upper 25%: (close - low) / (high - low) >= 0.75
    Bearish lower 25%: (close - low) / (high - low) <= 0.25
    Zero-range candles (high == low): close_location = None (fails expansion safely).
- VWAP confirmation: bullish requires close > VWAP, bearish requires close < VWAP.
- Standalone FVG detection (3-candle displacement gap):
    Bullish FVG: low[i] > high[i-2] and close[i-1] > open[i-1]
    Bearish FVG: high[i] < low[i-2] and close[i-1] < open[i-1]
- Exact expansion classification stages (highest-precedence order):
    1. FAILED_EXPANSION: after a breakout, price closes back inside ORB
       (close <= or_high for bullish, close >= or_low for bearish).
    2. FVG_PULLBACK: expansion occurred and price is retracing inside/toward a valid
       directional FVG zone OR within `pullback_atr_tolerance * ATR` of the ORB breakout level
       while staying outside ORB.
    3. EXTENDED: breakout/expansion occurred and price moved >= `extended_atr_mult * ATR`
       away from the ORB breakout level (never classified as FRESH_EXPANSION).
    4. FRESH_EXPANSION: newly confirmed breakout+expansion within `fresh_max_bars` bars
       (with RVOL >= 1.5, body/ATR >= 1.0, upper/lower 25% close, VWAP confirmed, not extended).
    5. EXPANSION_CONTINUATION: prior expansion confirmed and price continues moving
       directionally beyond the ORB breakout level (not pulling back, not extended, not failed).
    6. NONE: no confirmed breakout or expansion yet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import numpy as np
import pandas as pd

from app.strategy.engine import compute_session_vwap, normalize_ohlcv
from app.time_utils import ensure_ist, is_in_orb_range

OrbDirection = Literal["BULLISH", "BEARISH", "NONE"]
ExpansionStage = Literal[
    "FRESH_EXPANSION",
    "EXPANSION_CONTINUATION",
    "FVG_PULLBACK",
    "EXTENDED",
    "FAILED_EXPANSION",
    "NONE",
]
VwapStatus = Literal["ABOVE", "BELOW", "AT", "NA"]
FvgStatus = Literal["BULLISH", "BEARISH", "RETESTING", "NONE"]


@dataclass(frozen=True)
class MomentumConfig:
    atr_period: int = 14
    vol_lookback: int = 20
    min_rvol: float = 1.5
    min_body_atr_ratio: float = 1.0
    close_location_pct: float = 0.25  # upper 25% for bull, lower 25% for bear
    use_vwap: bool = True
    fresh_max_bars: int = 2
    extended_atr_mult: float = 2.0
    extended_pct_fallback: float = 2.5
    pullback_atr_tolerance: float = 0.5
    pullback_pct_fallback: float = 0.35


@dataclass
class MomentumFvgZone:
    direction: Literal["BULLISH", "BEARISH"]
    start_time: datetime
    confirm_time: datetime
    top: float
    bottom: float
    invalidated: bool = False
    retested: bool = False
    retest_time: datetime | None = None


@dataclass
class MomentumEvent:
    event_type: Literal["ORB_BREAKOUT", "EXPANSION", "PULLBACK", "FAILED_EXPANSION"]
    bar_index: int
    timestamp: datetime
    direction: Literal["BULLISH", "BEARISH"]
    price: float
    detail: str


@dataclass
class MomentumDaySummary:
    session_date: date
    or_high: float | None = None
    or_low: float | None = None
    orb_complete: bool = False
    orb_direction: OrbDirection = "NONE"
    breakout_level: float | None = None
    breakout_time: datetime | None = None
    expansion_time: datetime | None = None
    expansion_stage: ExpansionStage = "NONE"
    stage_reason: str | None = None

    last_bar_time: datetime | None = None
    last_close: float | None = None
    last_vwap: float | None = None
    vwap_status: VwapStatus = "NA"
    last_atr: float | None = None
    last_rvol: float | None = None
    expansion_rvol: float | None = None
    atr_expansion_ratio: float | None = None
    expansion_body_atr: float | None = None
    close_location: float | None = None
    fvg_status: FvgStatus = "NONE"
    fvg_top: float | None = None
    fvg_bottom: float | None = None

    distance_from_orb: float | None = None
    distance_from_orb_pct: float | None = None
    distance_from_orb_atr: float | None = None

    has_expanded: bool = False
    is_pullback_opportunity: bool = False
    is_extended: bool = False
    is_failed: bool = False
    bars_since_breakout: int | None = None


@dataclass
class MomentumResult:
    bars: pd.DataFrame
    fvg_zones: list[MomentumFvgZone] = field(default_factory=list)
    events: list[MomentumEvent] = field(default_factory=list)
    day_summaries: dict[date, MomentumDaySummary] = field(default_factory=dict)

    def summary_for_date(self, session_date: date) -> MomentumDaySummary | None:
        return self.day_summaries.get(session_date)

    @property
    def latest_summary(self) -> MomentumDaySummary | None:
        if not self.day_summaries:
            return None
        return self.day_summaries[max(self.day_summaries.keys())]


def _is_valid_price(val: float) -> bool:
    return math.isfinite(val) and val > 0.0


def _is_valid_vol(val: float) -> bool:
    return math.isfinite(val) and val >= 0.0


def _safe_float(val: object) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def compute_wilder_atr(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    period: int = 14,
) -> np.ndarray:
    """Compute Wilder's ATR(period) matching TradingView ta.atr(period)."""
    n = len(closes)
    atr = np.full(n, np.nan, dtype=np.float64)
    if n == 0 or period < 1:
        return atr

    tr = np.full(n, np.nan, dtype=np.float64)
    for i in range(n):
        h, l, c = highs[i], lows[i], closes[i]
        if not (_is_valid_price(h) and _is_valid_price(l) and _is_valid_price(c)):
            continue
        if i == 0 or not _is_valid_price(closes[i - 1]):
            tr[i] = max(0.0, h - l)
        else:
            pc = closes[i - 1]
            tr[i] = max(h - l, abs(h - pc), abs(l - pc))

    # Seed with simple average of first `period` valid TR values
    valid_indices = [i for i in range(n) if math.isfinite(tr[i])]
    if len(valid_indices) < period:
        return atr

    seed_indices = valid_indices[:period]
    seed_end = seed_indices[-1]
    prev_atr = float(np.mean([tr[idx] for idx in seed_indices]))
    atr[seed_end] = prev_atr

    for i in range(seed_end + 1, n):
        if math.isfinite(tr[i]):
            prev_atr = ((prev_atr * (period - 1)) + tr[i]) / period
        atr[i] = prev_atr

    return atr


def compute_prev_vol_sma(volumes: np.ndarray, lookback: int = 20) -> np.ndarray:
    """Mean volume of the PREVIOUS `lookback` completed candles (volumes[i-lookback:i])."""
    n = len(volumes)
    out = np.full(n, np.nan, dtype=np.float64)
    clean = np.where(np.isfinite(volumes) & (volumes >= 0.0), volumes, np.nan)
    sma = pd.Series(clean).rolling(window=lookback, min_periods=lookback).mean().to_numpy(dtype=np.float64)
    if n > 1:
        out[1:] = sma[: n - 1]
    return out


def compute_close_location(high: float, low: float, close: float) -> float | None:
    """Return 0.0 (at low) to 1.0 (at high), or None for zero-range/invalid bars."""
    if not (_is_valid_price(high) and _is_valid_price(low) and _is_valid_price(close)):
        return None
    rng = high - low
    if rng <= 0.0:
        return None
    return max(0.0, min(1.0, (close - low) / rng))


def evaluate_momentum_expansion(
    df: pd.DataFrame,
    config: MomentumConfig | None = None,
) -> MomentumResult:
    """Run the ORB Momentum Expansion scanner across completed OHLCV candles."""
    cfg = config or MomentumConfig()
    bars = normalize_ohlcv(df)
    if bars.empty:
        return MomentumResult(bars=bars)

    n = len(bars)
    timestamps = [ensure_ist(ts.to_pydatetime()) for ts in bars["timestamp"]]
    dates = [ts.date() for ts in timestamps]

    opens = bars["open"].to_numpy(dtype=np.float64)
    highs = bars["high"].to_numpy(dtype=np.float64)
    lows = bars["low"].to_numpy(dtype=np.float64)
    closes = bars["close"].to_numpy(dtype=np.float64)
    volumes = bars["volume"].to_numpy(dtype=np.float64)

    vwap_arr = compute_session_vwap(bars)
    atr_arr = compute_wilder_atr(highs, lows, closes, period=cfg.atr_period)
    prev_vol_arr = compute_prev_vol_sma(volumes, lookback=cfg.vol_lookback)
    in_range_arr = np.array([is_in_orb_range(ts) for ts in timestamps], dtype=bool)

    or_high_col = np.full(n, np.nan, dtype=np.float64)
    or_low_col = np.full(n, np.nan, dtype=np.float64)
    rvol_col = np.full(n, np.nan, dtype=np.float64)
    body_atr_col = np.full(n, np.nan, dtype=np.float64)
    stage_col: list[str] = ["NONE"] * n

    all_zones: list[MomentumFvgZone] = []
    events: list[MomentumEvent] = []
    day_summaries: dict[date, MomentumDaySummary] = {}

    prev_date: date | None = None
    or_high = math.nan
    or_low = math.nan
    orb_complete = False
    orb_dir: OrbDirection = "NONE"
    brk_bar_idx: int | None = None
    brk_level = math.nan
    brk_time: datetime | None = None

    has_expanded = False
    exp_bar_idx: int | None = None
    exp_time: datetime | None = None
    exp_rvol: float | None = None
    exp_body_atr: float | None = None
    exp_high_watermark = math.nan
    exp_low_watermark = math.nan
    pullback_marked = False
    failed = False
    day_zones: list[MomentumFvgZone] = []

    for i in range(n):
        ts = timestamps[i]
        cur_date = dates[i]

        if prev_date is None or cur_date != prev_date:
            prev_date = cur_date
            or_high = math.nan
            or_low = math.nan
            orb_complete = False
            orb_dir = "NONE"
            brk_bar_idx = None
            brk_level = math.nan
            brk_time = None
            has_expanded = False
            exp_bar_idx = None
            exp_time = None
            exp_rvol = None
            exp_body_atr = None
            exp_high_watermark = math.nan
            exp_low_watermark = math.nan
            pullback_marked = False
            failed = False
            day_zones = []
            day_summaries[cur_date] = MomentumDaySummary(session_date=cur_date)

        summary = day_summaries[cur_date]
        o, h, l, c, v = opens[i], highs[i], lows[i], closes[i], volumes[i]
        vw = vwap_arr[i]
        atr = atr_arr[i]
        avg_v = prev_vol_arr[i]
        valid_ohlc = _is_valid_price(o) and _is_valid_price(h) and _is_valid_price(l) and _is_valid_price(c)

        # Build Opening Range (09:15-09:30 IST)
        if in_range_arr[i] and _is_valid_price(h) and _is_valid_price(l):
            or_high = h if math.isnan(or_high) else max(or_high, h)
            or_low = l if math.isnan(or_low) else min(or_low, l)
        elif not in_range_arr[i] and not math.isnan(or_high) and not math.isnan(or_low):
            orb_complete = True

        or_high_col[i] = or_high
        or_low_col[i] = or_low

        # Relative volume vs previous 20 completed candles
        rvol = math.nan
        if _is_valid_vol(v) and v > 0 and math.isfinite(avg_v) and avg_v > 0:
            rvol = v / avg_v
            rvol_col[i] = rvol

        # Candle body relative to ATR(14)
        body_atr = math.nan
        if valid_ohlc and math.isfinite(atr) and atr > 0:
            body_atr = abs(c - o) / atr
            body_atr_col[i] = body_atr

        close_loc = compute_close_location(h, l, c) if valid_ohlc else None

        # VWAP status
        vwap_status: VwapStatus = "NA"
        if valid_ohlc and math.isfinite(vw) and vw > 0:
            if c > vw:
                vwap_status = "ABOVE"
            elif c < vw:
                vwap_status = "BELOW"
            else:
                vwap_status = "AT"

        # Detect standalone 3-candle displacement FVGs within the current session after ORB
        if orb_complete and i >= 2 and dates[i - 2] == cur_date and valid_ohlc:
            o1, c1 = opens[i - 1], closes[i - 1]
            h2, l2 = highs[i - 2], lows[i - 2]
            if _is_valid_price(o1) and _is_valid_price(c1) and _is_valid_price(h2) and _is_valid_price(l2):
                if l > h2 and c1 > o1:
                    zone = MomentumFvgZone(
                        direction="BULLISH",
                        start_time=timestamps[i - 2],
                        confirm_time=ts,
                        top=float(l),
                        bottom=float(h2),
                    )
                    day_zones.append(zone)
                    all_zones.append(zone)
                elif h < l2 and c1 < o1:
                    zone = MomentumFvgZone(
                        direction="BEARISH",
                        start_time=timestamps[i - 2],
                        confirm_time=ts,
                        top=float(l2),
                        bottom=float(h),
                    )
                    day_zones.append(zone)
                    all_zones.append(zone)

        # Track FVG invalidation on completed closes
        for z in day_zones:
            if z.invalidated or z.confirm_time == ts:
                continue
            if z.direction == "BULLISH" and valid_ohlc and c < z.bottom:
                z.invalidated = True
            elif z.direction == "BEARISH" and valid_ohlc and c > z.top:
                z.invalidated = True

        # Detect initial ORB breakout (only after 09:15-09:30 ORB is complete)
        if orb_complete and orb_dir == "NONE" and valid_ohlc:
            if c > or_high:
                orb_dir = "BULLISH"
                brk_bar_idx = i
                brk_level = or_high
                brk_time = ts
                failed = False
                events.append(
                    MomentumEvent(
                        event_type="ORB_BREAKOUT",
                        bar_index=i,
                        timestamp=ts,
                        direction="BULLISH",
                        price=float(c),
                        detail=f"Bullish ORB breakout above {or_high:.2f}",
                    )
                )
            elif c < or_low:
                orb_dir = "BEARISH"
                brk_bar_idx = i
                brk_level = or_low
                brk_time = ts
                failed = False
                events.append(
                    MomentumEvent(
                        event_type="ORB_BREAKOUT",
                        bar_index=i,
                        timestamp=ts,
                        direction="BEARISH",
                        price=float(c),
                        detail=f"Bearish ORB breakout below {or_low:.2f}",
                    )
                )

        # Distance metrics from ORB breakout level
        dist = math.nan
        dist_pct = math.nan
        dist_atr = math.nan
        if orb_dir != "NONE" and math.isfinite(brk_level) and brk_level > 0 and valid_ohlc:
            dist = (c - brk_level) if orb_dir == "BULLISH" else (brk_level - c)
            dist_pct = (dist / brk_level) * 100.0
            if math.isfinite(atr) and atr > 0:
                dist_atr = dist / atr

        # Check momentum expansion conditions on this completed candle
        is_expansion_candle = False
        if orb_dir != "NONE" and not failed and valid_ohlc:
            vol_ok = math.isfinite(rvol) and rvol >= cfg.min_rvol
            body_ok = math.isfinite(body_atr) and body_atr >= cfg.min_body_atr_ratio
            if orb_dir == "BULLISH":
                dir_ok = c > o and c > or_high
                loc_ok = close_loc is not None and close_loc >= (1.0 - cfg.close_location_pct)
                vwap_ok = (not cfg.use_vwap) or (vwap_status == "ABOVE")
            else:
                dir_ok = c < o and c < or_low
                loc_ok = close_loc is not None and close_loc <= cfg.close_location_pct
                vwap_ok = (not cfg.use_vwap) or (vwap_status == "BELOW")

            if vol_ok and body_ok and dir_ok and loc_ok and vwap_ok:
                is_expansion_candle = True
                if not has_expanded:
                    has_expanded = True
                    exp_bar_idx = i
                    exp_time = ts
                    exp_rvol = float(rvol)
                    exp_body_atr = float(body_atr)
                    exp_high_watermark = float(h)
                    exp_low_watermark = float(l)
                    events.append(
                        MomentumEvent(
                            event_type="EXPANSION",
                            bar_index=i,
                            timestamp=ts,
                            direction=orb_dir,
                            price=float(c),
                            detail=f"{orb_dir} expansion (RVOL={rvol:.2f}x, Body={body_atr:.2f}x ATR)",
                        )
                    )
                else:
                    if orb_dir == "BULLISH":
                        exp_high_watermark = max(exp_high_watermark, float(h))
                    else:
                        exp_low_watermark = min(exp_low_watermark, float(l))

        # Check failure (returned inside ORB)
        if orb_dir != "NONE" and brk_bar_idx is not None and i > brk_bar_idx and valid_ohlc:
            returned_inside = (c <= or_high) if orb_dir == "BULLISH" else (c >= or_low)
            if returned_inside:
                if not failed:
                    failed = True
                    events.append(
                        MomentumEvent(
                            event_type="FAILED_EXPANSION",
                            bar_index=i,
                            timestamp=ts,
                            direction=orb_dir,
                            price=float(c),
                            detail=f"{orb_dir} breakout failed (closed back inside ORB)",
                        )
                    )
            elif failed:
                # Remains FAILED for the session unless explicitly reclaimed; keep conservative classification
                pass

        # Active directional FVG zones
        active_dir_zones = [
            z for z in day_zones if (not z.invalidated) and z.direction == orb_dir
        ] if orb_dir != "NONE" else [z for z in day_zones if not z.invalidated]

        # Check if price is retracing towards a valid directional FVG or ORB breakout level
        retesting_fvg = False
        near_breakout_pullback = False
        if has_expanded and not failed and exp_bar_idx is not None and i > exp_bar_idx and valid_ohlc:
            for z in active_dir_zones:
                if z.confirm_time == ts:
                    continue
                if orb_dir == "BULLISH" and l <= z.top and c >= z.bottom:
                    retesting_fvg = True
                    z.retested = True
                    z.retest_time = ts
                    break
                if orb_dir == "BEARISH" and h >= z.bottom and c <= z.top:
                    retesting_fvg = True
                    z.retested = True
                    z.retest_time = ts
                    break
            if math.isfinite(dist_atr):
                near_breakout_pullback = 0.0 < dist_atr <= cfg.pullback_atr_tolerance
            elif math.isfinite(dist_pct):
                near_breakout_pullback = 0.0 < dist_pct <= cfg.pullback_pct_fallback

            # Only treat near-breakout as a pullback if price actually pulled back from peak
            if near_breakout_pullback:
                pulled_back = (
                    (c < exp_high_watermark and l <= brk_level + (atr * cfg.pullback_atr_tolerance if math.isfinite(atr) else brk_level * 0.0035))
                    if orb_dir == "BULLISH"
                    else (c > exp_low_watermark and h >= brk_level - (atr * cfg.pullback_atr_tolerance if math.isfinite(atr) else brk_level * 0.0035))
                )
                near_breakout_pullback = pulled_back

            if (retesting_fvg or near_breakout_pullback) and not pullback_marked:
                pullback_marked = True
                events.append(
                    MomentumEvent(
                        event_type="PULLBACK",
                        bar_index=i,
                        timestamp=ts,
                        direction=orb_dir,  # type: ignore[arg-type]
                        price=float(c),
                        detail=(
                            f"Pullback into valid {orb_dir.lower()} FVG"
                            if retesting_fvg
                            else f"Pullback near {orb_dir.lower()} ORB breakout level"
                        ),
                    )
                )

        # Update high/low watermark after expansion
        if has_expanded and not failed and valid_ohlc:
            if orb_dir == "BULLISH":
                exp_high_watermark = h if math.isnan(exp_high_watermark) else max(exp_high_watermark, float(h))
            else:
                exp_low_watermark = l if math.isnan(exp_low_watermark) else min(exp_low_watermark, float(l))

        # Check extended condition
        is_extended = False
        if orb_dir != "NONE" and not failed and math.isfinite(dist):
            if math.isfinite(dist_atr):
                is_extended = dist_atr >= cfg.extended_atr_mult
            elif math.isfinite(dist_pct):
                is_extended = dist_pct >= cfg.extended_pct_fallback

        # Classify exact ExpansionStage (precedence order documented in module docstring)
        stage: ExpansionStage = "NONE"
        reason: str | None = None
        bars_since_brk = (i - brk_bar_idx) if brk_bar_idx is not None else None
        bars_since_exp = (i - exp_bar_idx) if exp_bar_idx is not None else None

        if orb_dir != "NONE":
            if failed:
                stage = "FAILED_EXPANSION"
                reason = "CLOSED_INSIDE_ORB"
            elif has_expanded and (retesting_fvg or near_breakout_pullback):
                stage = "FVG_PULLBACK"
                reason = "RETESTING_FVG" if retesting_fvg else "NEAR_ORB_BREAKOUT"
            elif is_extended:
                stage = "EXTENDED"
                reason = f"DIST_ATR_{dist_atr:.1f}" if math.isfinite(dist_atr) else f"DIST_PCT_{dist_pct:.1f}"
            elif has_expanded and (
                (bars_since_brk is not None and bars_since_brk <= cfg.fresh_max_bars)
                or (bars_since_exp is not None and bars_since_exp == 0)
            ):
                stage = "FRESH_EXPANSION"
                reason = "FRESH_ORB_EXPANSION"
            elif has_expanded:
                stage = "EXPANSION_CONTINUATION"
                reason = "DIRECTIONAL_CONTINUATION"
            else:
                stage = "NONE"
                reason = "BREAKOUT_NO_EXPANSION"

        stage_col[i] = stage

        # Pick latest active FVG zone for summary display
        latest_zone = active_dir_zones[-1] if active_dir_zones else None
        if retesting_fvg:
            fvg_status: FvgStatus = "RETESTING"
        elif latest_zone is not None:
            fvg_status = latest_zone.direction
        else:
            fvg_status = "NONE"

        summary.or_high = _safe_float(or_high)
        summary.or_low = _safe_float(or_low)
        summary.orb_complete = orb_complete
        summary.orb_direction = orb_dir
        summary.breakout_level = _safe_float(brk_level)
        summary.breakout_time = brk_time
        summary.expansion_time = exp_time
        summary.expansion_stage = stage
        summary.stage_reason = reason
        summary.last_bar_time = ts
        summary.last_close = _safe_float(c)
        summary.last_vwap = _safe_float(vw)
        summary.vwap_status = vwap_status
        summary.last_atr = _safe_float(atr)
        summary.last_rvol = _safe_float(rvol)
        summary.expansion_rvol = exp_rvol
        summary.atr_expansion_ratio = _safe_float(body_atr)
        summary.expansion_body_atr = exp_body_atr
        summary.close_location = round(close_loc, 4) if close_loc is not None else None
        summary.fvg_status = fvg_status
        summary.fvg_top = latest_zone.top if latest_zone else None
        summary.fvg_bottom = latest_zone.bottom if latest_zone else None
        summary.distance_from_orb = _safe_float(dist)
        summary.distance_from_orb_pct = _safe_float(dist_pct)
        summary.distance_from_orb_atr = _safe_float(dist_atr)
        summary.has_expanded = has_expanded
        summary.is_pullback_opportunity = stage == "FVG_PULLBACK"
        summary.is_extended = stage == "EXTENDED"
        summary.is_failed = stage == "FAILED_EXPANSION"
        summary.bars_since_breakout = bars_since_brk

    bars["or_high"] = or_high_col
    bars["or_low"] = or_low_col
    bars["vwap"] = vwap_arr
    bars["atr"] = atr_arr
    bars["prev_vol_sma"] = prev_vol_arr
    bars["rvol"] = rvol_col
    bars["body_atr_ratio"] = body_atr_col
    bars["expansion_stage"] = stage_col

    return MomentumResult(
        bars=bars,
        fvg_zones=all_zones,
        events=events,
        day_summaries=day_summaries,
    )
