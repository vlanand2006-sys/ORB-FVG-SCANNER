"""Comprehensive unit and API tests for the ORB Momentum Expansion Scanner."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.momentum_routes import MomentumRow, _sort_momentum_rows
from app.db import build_engine, get_db, init_db
from app.models import CandleRecord, StockRecord
from app.strategy.momentum import (
    MomentumConfig,
    compute_close_location,
    compute_prev_vol_sma,
    compute_wilder_atr,
    evaluate_momentum_expansion,
)
from app.time_utils import IST, now_ist
from main import create_app


def _bar(ts: datetime, o: float, h: float, l: float, c: float, v: float) -> dict:
    return {"timestamp": ts, "open": o, "high": h, "low": l, "close": c, "volume": v}


def _warmup(prior_day: date, count: int = 25, base: float = 1000.0, vol: float = 1000.0, spread: float = 4.0) -> list[dict]:
    """Stable prior-day bars so ATR(14) ≈ spread (~4.0) and prev-20 vol SMA = vol (1000)."""
    start = datetime(prior_day.year, prior_day.month, prior_day.day, 12, 0, tzinfo=IST)
    half = spread / 2.0
    return [
        _bar(start + timedelta(minutes=5 * i), base, base + half, base - half, base, vol)
        for i in range(count)
    ]


def _orb(day: date, high: float = 1004.0, low: float = 996.0, vol: float = 1000.0) -> list[dict]:
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    return [
        _bar(t(9, 15), 1000, high - 1, low + 1, 1001, vol),
        _bar(t(9, 20), 1001, high, low + 1, 999, vol),
        _bar(t(9, 25), 999, high - 1, low, 1000, vol),
    ]


def test_atr14_and_prev_vol_sma_indexing() -> None:
    vols = np.arange(1.0, 26.0)
    prev_sma = compute_prev_vol_sma(vols, lookback=20)
    assert np.isnan(prev_sma[19])
    # At index 20, average of previous 20 completed bars = vols[0:20]
    assert prev_sma[20] == pytest.approx(np.mean(vols[0:20]))
    assert prev_sma[21] == pytest.approx(np.mean(vols[1:21]))

    h = np.full(20, 102.0)
    l = np.full(20, 98.0)
    c = np.full(20, 100.0)
    atr = compute_wilder_atr(h, l, c, period=14)
    assert np.isnan(atr[12])
    assert atr[13] == pytest.approx(4.0)
    assert atr[19] == pytest.approx(4.0)


def test_zero_range_candle_safe() -> None:
    assert compute_close_location(100.0, 100.0, 100.0) is None
    assert compute_close_location(100.0, 96.0, 99.0) == pytest.approx(0.75)
    assert compute_close_location(100.0, 96.0, 97.0) == pytest.approx(0.25)

    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = _warmup(prior) + _orb(day) + [_bar(t(9, 30), 1006, 1006, 1006, 1006, 5000)]
    res = evaluate_momentum_expansion(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.close_location is None
    assert s.has_expanded is False
    assert s.expansion_stage == "NONE"


def test_bullish_fresh_expansion_confirmed() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    # ATR ≈ 4..5, OR High = 1004; breakout bar body=7 (>1x ATR), close=1010 near high=1010.5 (upper 25%), vol=2500 (2.5x), > VWAP
    bars = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 1003, 1010.5, 1002.5, 1010.0, 2500),
    ]
    res = evaluate_momentum_expansion(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.orb_direction == "BULLISH"
    assert s.expansion_stage == "FRESH_EXPANSION"
    assert s.has_expanded is True
    assert s.vwap_status == "ABOVE"
    assert s.expansion_rvol is not None and s.expansion_rvol >= 1.5
    assert s.expansion_body_atr is not None and s.expansion_body_atr >= 1.0
    assert any(e.event_type == "ORB_BREAKOUT" for e in res.events)
    assert any(e.event_type == "EXPANSION" for e in res.events)


def test_bearish_fresh_expansion_confirmed() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    bars = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 997, 997.5, 989.5, 990.0, 2400),
    ]
    res = evaluate_momentum_expansion(pd.DataFrame(bars))
    s = res.summary_for_date(day)
    assert s is not None
    assert s.orb_direction == "BEARISH"
    assert s.expansion_stage == "FRESH_EXPANSION"
    assert s.vwap_status == "BELOW"


def test_volume_and_missing_volume_reject_expansion() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)

    # Low volume (1.2x < 1.5x)
    bars_low = _warmup(prior) + _orb(day) + [_bar(t(9, 30), 1003, 1010.5, 1002.5, 1010.0, 1200)]
    s_low = evaluate_momentum_expansion(pd.DataFrame(bars_low)).summary_for_date(day)
    assert s_low is not None and s_low.orb_direction == "BULLISH" and s_low.has_expanded is False

    # Missing NaN volume
    bars_nan = _warmup(prior) + _orb(day) + [_bar(t(9, 30), 1003, 1010.5, 1002.5, 1010.0, float("nan"))]
    s_nan = evaluate_momentum_expansion(pd.DataFrame(bars_nan)).summary_for_date(day)
    assert s_nan is not None and s_nan.has_expanded is False and s_nan.last_rvol is None


def test_vwap_filter_blocks_expansion_when_wrong_side() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    # Heavy high-price volume at 09:20 lifts session VWAP way above 1010
    bars = _warmup(prior, spread=4.0) + [
        _bar(t(9, 15), 1000, 1003, 997, 1001, 1000),
        _bar(t(9, 20), 1002, 1004, 1002, 1003.5, 1000),
        _bar(t(9, 25), 1000, 1004, 996, 1000, 1000),
        _bar(t(9, 30), 1000, 1040, 1000, 1001, 50000),  # pulls VWAP up ~1012.5
        _bar(t(9, 35), 1001, 1010.5, 1000.5, 1010.0, 8000),  # RVOL ~2.3x, body > ATR, upper 25%, but close < VWAP
    ]
    res_on = evaluate_momentum_expansion(pd.DataFrame(bars), MomentumConfig(use_vwap=True))
    s_on = res_on.summary_for_date(day)
    assert s_on is not None and s_on.vwap_status == "BELOW" and s_on.has_expanded is False

    res_off = evaluate_momentum_expansion(pd.DataFrame(bars), MomentumConfig(use_vwap=False))
    assert res_off.summary_for_date(day).has_expanded is True


def test_continuation_extended_fvg_pullback_and_failed_stages() -> None:
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)

    # Continuation after 3 bars (> fresh_max_bars=2), staying within < 2x ATR of ORB High (1004)
    bars_cont = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 1003, 1010.0, 1002.5, 1009.5, 2500),  # bar 0: FRESH_EXPANSION
        _bar(t(9, 35), 1009.5, 1011.0, 1008.5, 1010.2, 900),
        _bar(t(9, 40), 1010.2, 1011.5, 1009.0, 1010.8, 900),
        _bar(t(9, 45), 1010.8, 1012.0, 1009.5, 1011.0, 900),  # bar 3: CONTINUATION
    ]
    s_cont = evaluate_momentum_expansion(pd.DataFrame(bars_cont)).summary_for_date(day)
    assert s_cont is not None and s_cont.expansion_stage == "EXPANSION_CONTINUATION"

    # Extended: moved far beyond 2x ATR from ORB High (1004)
    bars_ext = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 1003, 1022.0, 1002.5, 1021.5, 3000),  # dist = 17.5 >> 2x ATR
    ]
    s_ext = evaluate_momentum_expansion(pd.DataFrame(bars_ext)).summary_for_date(day)
    assert s_ext is not None and s_ext.expansion_stage == "EXTENDED"
    assert s_ext.is_extended is True

    # FVG Pullback: bullish displacement creates FVG [1004, 1008], next bar pulls back into FVG
    bars_pb = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 1003, 1010.5, 1002.5, 1010.0, 2500),  # [1] expansion
        _bar(t(9, 35), 1010, 1013.0, 1008.0, 1012.0, 1200),  # [0] FVG: low(1008) > high[2](1003)
        _bar(t(9, 40), 1011.5, 1012.0, 1006.5, 1008.5, 1000),  # pulls back into FVG [1003..1008]
    ]
    res_pb = evaluate_momentum_expansion(pd.DataFrame(bars_pb))
    s_pb = res_pb.summary_for_date(day)
    assert s_pb is not None and s_pb.expansion_stage == "FVG_PULLBACK"
    assert s_pb.is_pullback_opportunity is True
    assert s_pb.fvg_status == "RETESTING"

    # Failed expansion: closes back inside ORB (<= 1004)
    bars_fail = _warmup(prior, spread=4.0) + _orb(day, high=1004.0, low=996.0) + [
        _bar(t(9, 30), 1003, 1010.5, 1002.5, 1010.0, 2500),
        _bar(t(9, 35), 1009, 1009.5, 1001.0, 1002.0, 2000),
    ]
    res_fail = evaluate_momentum_expansion(pd.DataFrame(bars_fail))
    s_fail = res_fail.summary_for_date(day)
    assert s_fail is not None and s_fail.expansion_stage == "FAILED_EXPANSION"
    assert s_fail.is_failed is True
    assert any(e.event_type == "FAILED_EXPANSION" for e in res_fail.events)


def test_momentum_sorting_modes_all_six() -> None:
    t0 = datetime(2026, 12, 23, 9, 30, tzinfo=IST)

    def make(sym: str, rank: int, stage: str, rvol: float, body_atr: float, pct: float, dist_pct: float, mins: int) -> MomentumRow:
        return MomentumRow(
            symbol=sym, yahoo_symbol=f"{sym}.NS", company_name=sym, mc_rank=rank,
            price=500.0, pct_change=pct, in_nifty500=True, in_nifty100=False, in_current_source=True,
            orb_high=500.0, orb_low=495.0, orb_direction="BULLISH", breakout_level=500.0,
            breakout_time=t0 + timedelta(minutes=mins), expansion_time=t0 + timedelta(minutes=mins),
            rvol=rvol, expansion_rvol=rvol, atr=5.0, atr_expansion_ratio=body_atr,
            expansion_body_atr=body_atr, close_location=0.9, vwap=498.0, vwap_status="ABOVE",
            fvg_status="BULLISH", fvg_top=502.0, fvg_bottom=500.0, expansion_stage=stage,
            stage_reason=None, distance_from_orb=dist_pct * 5, distance_from_orb_pct=dist_pct,
            distance_from_orb_atr=dist_pct, bars_since_breakout=1, last_candle_time=now_ist(),
            freshness_label="STALE", data_delay_seconds=1000, is_actionable_live=False,
        )

    rows = [
        make("OLD_BIG", 1, "EXPANSION_CONTINUATION", 2.0, 3.0, 5.5, 1.5, 0),
        make("NEW_RVOL", 2, "FRESH_EXPANSION", 6.0, 1.5, 2.0, 0.8, 30),
        make("PB_NEAR", 3, "FVG_PULLBACK", 3.0, 2.0, 1.2, 0.2, 15),
    ]
    assert [r.symbol for r in _sort_momentum_rows(rows, "freshest")][0] == "NEW_RVOL"
    assert [r.symbol for r in _sort_momentum_rows(rows, "rvol")][0] == "NEW_RVOL"
    assert [r.symbol for r in _sort_momentum_rows(rows, "expansion")][0] == "OLD_BIG"
    assert [r.symbol for r in _sort_momentum_rows(rows, "pct_change")][0] == "OLD_BIG"
    assert [r.symbol for r in _sort_momentum_rows(rows, "pullback")][0] == "PB_NEAR"
    assert [r.symbol for r in _sort_momentum_rows(rows, "nearest_orb")][0] == "PB_NEAR"


def test_momentum_api_stale_guard_with_db_fallback() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    hist_day = date(2026, 12, 22)
    prior = date(2026, 12, 21)
    with SessionLocal() as db:
        db.add(
            StockRecord(
                symbol="TESTSTK", yahoo_symbol="TESTSTK.NS", company_name="Test Stock Ltd",
                price=1010.0, pct_change=2.5, mc_rank=1, in_current_source=True,
                in_nifty500=True, in_nifty100=True, session_date=date.today(),
            )
        )
        bars = _warmup(prior) + _orb(hist_day) + [
            _bar(datetime(2026, 12, 22, 9, 30, tzinfo=IST), 1003, 1010.5, 1002.5, 1010.0, 2500)
        ]
        for b in bars:
            db.add(
                CandleRecord(
                    symbol="TESTSTK", timeframe="5m", session_date=b["timestamp"].date(),
                    timestamp=b["timestamp"], open=b["open"], high=b["high"],
                    low=b["low"], close=b["close"], volume=b["volume"],
                )
            )
        db.commit()

    app = create_app()

    def override_db():
        with SessionLocal() as db:
            yield db

    from app.api.routes import get_scanner_service
    from app.services.scanner import ScannerService

    dummy_svc = ScannerService()
    dummy_svc.yahoo.fetch_candles_batch = lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("offline"))
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_scanner_service] = lambda: dummy_svc

    client = TestClient(app)
    resp = client.get("/api/momentum?timeframe=5m&universe=NIFTY500&sort=freshest")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["freshness_label"] == "STALE"
    assert payload["counts"]["total"] == 1
    assert payload["rows"][0]["symbol"] == "TESTSTK"
    assert payload["rows"][0]["expansion_stage"] == "FRESH_EXPANSION"
    assert payload["rows"][0]["is_actionable_live"] is False  # historical MUST NOT be live!

    cresp = client.get("/api/momentum/chart/TESTSTK?timeframe=5m")
    assert cresp.status_code == 200
    cdata = cresp.json()
    assert cdata["is_actionable_live"] is False
    assert cdata["freshness_label"] == "STALE"
    assert len(cdata["candles"]) >= 4
