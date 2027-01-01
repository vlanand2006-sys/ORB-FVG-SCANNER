"""Comprehensive tests comparing Python engine against Pine Script v6 rules."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.strategy.engine import (
    StrategyConfig,
    compute_avg_vol_lag2,
    compute_session_vwap,
    evaluate_strategy,
)
from app.strategy.risk import calculate_risk_plan
from app.time_utils import IST


def _make_bar(ts: datetime, o: float, h: float, l: float, c: float, v: float) -> dict:
    return {
        "timestamp": ts,
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
    }


def _prior_warmup_bars(day: date, count: int = 25, base_price: float = 1000.0, vol: float = 1000.0) -> list[dict]:
    """Build prior trading-day completed 5m bars so ta.sma(volume, 20)[2] is populated."""
    start = datetime(day.year, day.month, day.day, 12, 0, tzinfo=IST)
    bars = []
    for i in range(count):
        ts = start + timedelta(minutes=5 * i)
        bars.append(_make_bar(ts, base_price, base_price + 2, base_price - 2, base_price, vol))
    return bars


def _orb_bars(day: date, orb_high: float = 1010.0, orb_low: float = 990.0, vol: float = 1000.0) -> list[dict]:
    """Three 5m candles covering 09:15, 09:20, 09:25 IST."""
    base = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    mid = (orb_high + orb_low) / 2.0
    return [
        _make_bar(base, mid, orb_high - 2, orb_low + 2, mid + 1, vol),
        _make_bar(base + timedelta(minutes=5), mid, orb_high, orb_low + 1, mid - 1, vol),
        _make_bar(base + timedelta(minutes=10), mid, orb_high - 1, orb_low, mid, vol),
    ]


def _setup_bullish_fvg_bars(day: date, brk_vol: float = 2000.0, prior_vol: float = 1000.0) -> list[dict]:
    """Construct exact bullish breakout + FVG sequence starting at 09:30 IST.

    OR High = 1010, OR Low = 990.
    09:30 [2]: close=1008 <= 1010, high=1010
    09:35 [1]: bullish breakout close=1020 > 1010, open=1008, vol=brk_vol (2x avg)
    09:40 [0]: FVG confirm low=1015 > high[2]=1010 -> top=1015, bot=1010, stopLvl=min(1015, 1007, 998)=998
    """
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    return _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=prior_vol) + [
        _make_bar(t(9, 30), 1002, 1010, 998, 1008, prior_vol),
        _make_bar(t(9, 35), 1008, 1022, 1007, 1020, brk_vol),
        _make_bar(t(9, 40), 1020, 1026, 1015, 1024, prior_vol),
    ]


def _setup_bearish_fvg_bars(day: date, brk_vol: float = 2000.0, prior_vol: float = 1000.0) -> list[dict]:
    """Construct exact bearish breakout + FVG sequence starting at 09:30 IST.

    OR High = 1010, OR Low = 990.
    09:30 [2]: close=992 >= 990, low=990, high=1002
    09:35 [1]: bearish breakout close=980 < 990, open=992, vol=brk_vol
    09:40 [0]: FVG confirm high=985 < low[2]=990 -> top=990, bot=985, stopLvl=max(985, 993, 1002)=1002
    """
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    return _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=prior_vol) + [
        _make_bar(t(9, 30), 998, 1002, 990, 992, prior_vol),
        _make_bar(t(9, 35), 992, 993, 978, 980, brk_vol),
        _make_bar(t(9, 40), 980, 985, 974, 976, prior_vol),
    ]


def test_opening_range_calculation_and_daily_reset() -> None:
    d1 = date(2026, 12, 22)  # Tuesday
    d2 = date(2026, 12, 23)  # Wednesday
    bars = (
        _orb_bars(d1, orb_high=505.0, orb_low=495.0)
        + [_make_bar(datetime(2026, 12, 22, 9, 30, tzinfo=IST), 500, 520, 480, 510, 1000)]
        + _orb_bars(d2, orb_high=610.0, orb_low=590.0)
        + [_make_bar(datetime(2026, 12, 23, 9, 30, tzinfo=IST), 600, 615, 585, 602, 1000)]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    s1 = res.summary_for_date(d1)
    s2 = res.summary_for_date(d2)
    assert s1 is not None and s2 is not None
    assert s1.or_high == 505.0 and s1.or_low == 495.0 and s1.orb_complete is True
    assert s2.or_high == 610.0 and s2.or_low == 590.0 and s2.orb_complete is True


def test_volume_average_lag2_exact_indexing() -> None:
    vols = np.arange(1.0, 26.0)
    avg = compute_avg_vol_lag2(vols, window=20, lag=2)
    # First valid index is 21 (20-bar SMA ending at index 19 -> vols[0:20])
    assert np.isnan(avg[20])
    assert avg[21] == pytest.approx(np.mean(vols[0:20]))
    assert avg[22] == pytest.approx(np.mean(vols[1:21]))
    assert avg[24] == pytest.approx(np.mean(vols[3:23]))


def test_session_vwap_hlc3_and_daily_reset() -> None:
    d1 = date(2026, 12, 22)
    d2 = date(2026, 12, 23)
    df = pd.DataFrame(
        [
            _make_bar(datetime(2026, 12, 22, 9, 15, tzinfo=IST), 100, 105, 95, 102, 100),  # hlc3 = 100.6667
            _make_bar(datetime(2026, 12, 22, 9, 20, tzinfo=IST), 102, 110, 100, 108, 200),  # hlc3 = 106.0
            _make_bar(datetime(2026, 12, 23, 9, 15, tzinfo=IST), 200, 204, 196, 200, 50),   # reset: hlc3 = 200.0
        ]
    )
    vw = compute_session_vwap(df)
    tp0 = (105 + 95 + 102) / 3.0
    tp1 = (110 + 100 + 108) / 3.0
    assert vw[0] == pytest.approx(tp0)
    assert vw[1] == pytest.approx((tp0 * 100 + tp1 * 200) / 300.0)
    assert vw[2] == pytest.approx(200.0)
    assert d1 != d2


def test_bullish_fvg_and_retest_generates_buy() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = (
        _prior_warmup_bars(prior, count=25, base_price=1000.0, vol=1000.0)
        + _setup_bullish_fvg_bars(day, brk_vol=2000.0, prior_vol=1000.0)
        + [
            # Retest candle (bar_index = start_bar + 1): low <= top(1015), close > top(1015), bullish, > VWAP
            _make_bar(t(9, 45), 1016, 1025, 1013, 1023, 1200),
        ]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.signal == "BUY"
    assert s.orb_breakout == "BULLISH"
    assert s.fvg_state == "BULLISH"
    assert s.retest_state == "CONFIRMED"
    assert s.volume_confirm == "CONFIRMED"
    assert s.fvg_top == 1015.0
    assert s.fvg_bottom == 1010.0
    assert s.last_rvol == pytest.approx(2.0)
    assert s.risk_plan is not None
    # stopLvl = min(1015, 1007, 998) = 998; confirm low = 1013 -> SL = 998
    assert s.risk_plan.stop_loss == 998.0
    risk = 1023.0 - 998.0
    assert s.risk_plan.target == pytest.approx(1023.0 + 2.0 * risk)
    # 0.5% of 100,000 = 500; 500 / 25 = 20 shares
    assert s.risk_plan.quantity == 20


def test_bearish_fvg_and_retest_generates_sell() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = (
        _prior_warmup_bars(prior, count=25, base_price=1000.0, vol=1000.0)
        + _setup_bearish_fvg_bars(day, brk_vol=1600.0, prior_vol=1000.0)
        + [
            # Retest candle: high >= bot(985), close < bot(985), bearish, < VWAP
            _make_bar(t(9, 45), 984, 987, 972, 975, 1100),
        ]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.signal == "SELL"
    assert s.orb_breakout == "BEARISH"
    assert s.fvg_state == "BEARISH"
    assert s.retest_state == "CONFIRMED"
    assert s.fvg_top == 990.0
    assert s.fvg_bottom == 985.0
    assert s.last_rvol == pytest.approx(1.6)
    assert s.risk_plan is not None
    assert s.risk_plan.stop_loss == 1002.0
    risk = 1002.0 - 975.0
    assert s.risk_plan.target == pytest.approx(975.0 - 2.0 * risk)
    assert s.risk_plan.quantity == math.floor(500.0 / risk)


def test_breakout_requires_previous_candle_not_beyond_orb() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = (
        _prior_warmup_bars(prior, count=25, base_price=1000.0, vol=1000.0)
        + _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=1000.0)
        + [
            # [2] already closed ABOVE OR High (1012 > 1010); 09:35 low=1008 overlaps 09:25 high=1009 so no earlier FVG
            _make_bar(t(9, 30), 1005, 1013, 1004, 1012, 1000),
            _make_bar(t(9, 35), 1012, 1025, 1008, 1022, 2500),
            _make_bar(t(9, 40), 1022, 1028, 1018, 1026, 1000),
        ]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    assert len(res.fvg_zones) == 0
    s = res.summary_for_date(day)
    assert s is not None and s.signal == "WAITING" and s.orb_breakout == "NONE"


def test_bullish_setup_invalidation_close_below_fvg_bottom() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = (
        _prior_warmup_bars(prior, count=25, base_price=1000.0, vol=1000.0)
        + _setup_bullish_fvg_bars(day, brk_vol=2000.0, prior_vol=1000.0)
        + [
            # Close 1009 < bot(1010) -> invalidated
            _make_bar(t(9, 45), 1018, 1019, 1008, 1009, 1200),
            # Later candle would otherwise look like a retest, must NOT trigger
            _make_bar(t(9, 50), 1010, 1022, 1010, 1020, 1200),
        ]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.signal == "REJECTED"
    assert s.status_reason == "FVG_INVALIDATED"
    assert res.fvg_zones[0].status == "REJECTED"


def test_six_candle_retest_expiry_exact_boundary() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)

    # Case A: Retest on exactly bar_index - start_bar == 6 -> STILL VALID (BUY)
    waiting_6 = [
        _make_bar(t(9, 45) + timedelta(minutes=5 * k), 1020, 1025, 1018, 1022, 900)
        for k in range(5)
    ]
    retest_on_6 = [_make_bar(t(10, 10), 1016, 1024, 1014, 1023, 1200)]
    res_ok = evaluate_strategy(
        pd.DataFrame(
            _prior_warmup_bars(prior) + _setup_bullish_fvg_bars(day) + waiting_6 + retest_on_6
        )
    )
    assert res_ok.summary_for_date(day).signal == "BUY"

    # Case B: Retest on bar_index - start_bar == 7 (> maxWait=6) -> EXPIRED
    waiting_6_bars = [
        _make_bar(t(9, 45) + timedelta(minutes=5 * k), 1020, 1025, 1018, 1022, 900)
        for k in range(6)
    ]
    retest_on_7 = [_make_bar(t(10, 15), 1016, 1024, 1014, 1023, 1200)]
    res_exp = evaluate_strategy(
        pd.DataFrame(
            _prior_warmup_bars(prior) + _setup_bullish_fvg_bars(day) + waiting_6_bars + retest_on_7
        )
    )
    s_exp = res_exp.summary_for_date(day)
    assert s_exp is not None
    assert s_exp.signal == "EXPIRED"
    assert s_exp.status_reason == "RETEST_WINDOW_EXPIRED"


def test_volume_filter_and_missing_volume_rejected() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)

    # Low volume: 1.4x < 1.5x
    bars_low = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _setup_bullish_fvg_bars(day, brk_vol=1400.0, prior_vol=1000.0)
        + [_make_bar(t(9, 45), 1016, 1025, 1013, 1023, 1200)]
    )
    res_low = evaluate_strategy(pd.DataFrame(bars_low))
    s_low = res_low.summary_for_date(day)
    assert s_low is not None
    assert s_low.signal == "REJECTED"
    assert s_low.volume_confirm == "FAILED"
    assert s_low.status_reason == "LOW_VOLUME"
    assert len(res_low.fvg_zones) == 0

    # Missing/NaN breakout volume
    bars_nan = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _setup_bullish_fvg_bars(day, brk_vol=float("nan"), prior_vol=1000.0)
        + [_make_bar(t(9, 45), 1016, 1025, 1013, 1023, 1200)]
    )
    res_nan = evaluate_strategy(pd.DataFrame(bars_nan))
    s_nan = res_nan.summary_for_date(day)
    assert s_nan is not None
    assert s_nan.signal == "REJECTED"
    assert s_nan.status_reason == "MISSING_OR_INVALID_VOLUME"


def test_vwap_filter_blocks_retest_below_vwap() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    # Huge high-price volume on 09:40 lifts VWAP way above 1023
    bars = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=1000.0)
        + [
            _make_bar(t(9, 30), 1002, 1010, 998, 1008, 1000),
            _make_bar(t(9, 35), 1008, 1022, 1007, 1020, 2000),
            _make_bar(t(9, 40), 1020, 1100, 1015, 1090, 50000),
            _make_bar(t(9, 45), 1016, 1025, 1013, 1023, 1000),  # bullish retest, but close < VWAP
        ]
    )
    res_filtered = evaluate_strategy(pd.DataFrame(bars), StrategyConfig(use_vwap=True))
    assert res_filtered.summary_for_date(day).signal == "WAITING"

    res_unfiltered = evaluate_strategy(pd.DataFrame(bars), StrategyConfig(use_vwap=False))
    assert res_unfiltered.summary_for_date(day).signal == "BUY"


def test_first_confirmed_setup_only_per_day() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _setup_bullish_fvg_bars(day, brk_vol=2000.0, prior_vol=1000.0)
        + [
            _make_bar(t(9, 45), 1016, 1025, 1013, 1023, 1200),  # First BUY
            # Second bearish breakout+FVG+retest later same day must be ignored
            _make_bar(t(9, 50), 998, 1002, 990, 992, 1000),
            _make_bar(t(9, 55), 992, 993, 978, 980, 3000),
            _make_bar(t(10, 0), 980, 985, 974, 976, 1000),
            _make_bar(t(10, 5), 984, 987, 972, 975, 1100),
        ]
    )
    res = evaluate_strategy(pd.DataFrame(bars))
    signals = [e for e in res.events if e.event_type in ("RETEST_BUY", "RETEST_SELL")]
    assert len(signals) == 1
    assert signals[0].event_type == "RETEST_BUY"
    assert res.summary_for_date(day).signal == "BUY"


def test_no_entry_after_1430_and_no_10am_restriction() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)

    # Confirm BUY right after 10:00 (e.g. 10:05) — must be ALLOWED (no 10:00 restriction)
    quiet_until_10 = [
        _make_bar(t(9, 30) + timedelta(minutes=5 * k), 1000, 1008, 992, 1002, 1000)
        for k in range(6)  # 09:30..09:55
    ]
    bars_after_10 = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=1000.0)
        + quiet_until_10
        + [
            _make_bar(t(10, 0), 1002, 1010, 998, 1008, 1000),
            _make_bar(t(10, 5), 1008, 1022, 1007, 1020, 2000),
            _make_bar(t(10, 10), 1020, 1026, 1015, 1024, 1000),
            _make_bar(t(10, 15), 1016, 1025, 1013, 1023, 1200),
        ]
    )
    assert evaluate_strategy(pd.DataFrame(bars_after_10)).summary_for_date(day).signal == "BUY"

    # Breakout at 14:25, FVG confirm at 14:30 (outside canEnter 0930-1430) -> NOT triggered
    quiet_until_1420 = [
        _make_bar(t(9, 30) + timedelta(minutes=5 * k), 1000, 1008, 992, 1002, 1000)
        for k in range(58)  # 09:30..14:15
    ]
    bars_late = (
        _prior_warmup_bars(prior, vol=1000.0)
        + _orb_bars(day, orb_high=1010.0, orb_low=990.0, vol=1000.0)
        + quiet_until_1420
        + [
            _make_bar(t(14, 20), 1002, 1010, 998, 1008, 1000),
            _make_bar(t(14, 25), 1008, 1022, 1007, 1020, 2000),
            _make_bar(t(14, 30), 1020, 1026, 1015, 1024, 1000),
        ]
    )
    assert len(evaluate_strategy(pd.DataFrame(bars_late)).fvg_zones) == 0


def test_missing_data_and_empty_df_safe() -> None:
    empty_res = evaluate_strategy(pd.DataFrame())
    assert empty_res.latest_summary is None
    assert empty_res.fvg_zones == []

    day = date(2026, 12, 23)
    df_nan = pd.DataFrame(
        [
            _make_bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST), np.nan, np.nan, np.nan, np.nan, 0),
            _make_bar(datetime(day.year, day.month, day.day, 9, 20, tzinfo=IST), 100, 105, 95, 102, np.nan),
        ]
    )
    res_nan = evaluate_strategy(df_nan)
    s = res_nan.summary_for_date(day)
    assert s is not None
    assert s.or_high == 105.0 and s.or_low == 95.0


def test_risk_plan_caps_quantity_by_equity() -> None:
    # Very tight stop loss: risk = 0.50 -> raw risk qty = 500/0.5 = 1000 shares,
    # but equity/price = 100000/5000 = 20 shares -> capped at 20!
    plan = calculate_risk_plan(
        side="BUY",
        close_price=5000.0,
        stop_lvl=4999.5,
        confirm_low=4999.8,
        confirm_high=5005.0,
        initial_capital=100000.0,
        risk_pct=0.5,
        rr=2.0,
    )
    assert plan is not None
    assert plan.quantity == 20
    assert plan.target == 5001.0
