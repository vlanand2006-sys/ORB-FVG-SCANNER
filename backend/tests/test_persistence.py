"""Tests for database unique constraints, duplicate signal prevention, and worker restart state."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db import build_engine, init_db
from app.models import (
    CandleRecord,
    ConfirmedSignalRecord,
    ScannerStateRecord,
    StockRecord,
)
from app.services.scanner import ScannerService
from app.strategy.engine import evaluate_strategy
from app.time_utils import IST


def _make_session():
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_unique_constraints_prevent_duplicate_candles_and_signals() -> None:
    db = _make_session()
    ts = datetime(2026, 12, 23, 9, 30, tzinfo=IST)
    d = date(2026, 12, 23)

    db.add(CandleRecord(symbol="INFY", timeframe="5m", session_date=d, timestamp=ts, open=100, high=102, low=99, close=101, volume=500))
    db.commit()
    db.add(CandleRecord(symbol="INFY", timeframe="5m", session_date=d, timestamp=ts, open=100, high=102, low=99, close=101, volume=500))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    db.add(
        ConfirmedSignalRecord(
            symbol="INFY",
            timeframe="5m",
            session_date=d,
            signal="BUY",
            direction="BULLISH",
            retest_time=ts,
            reference_price=102.0,
            stop_loss=98.0,
            target=110.0,
            risk_per_share=4.0,
            ref_quantity=12,
        )
    )
    db.commit()
    db.add(
        ConfirmedSignalRecord(
            symbol="INFY",
            timeframe="5m",
            session_date=d,
            signal="SELL",
            direction="BEARISH",
            retest_time=ts + timedelta(minutes=15),
            reference_price=97.0,
            stop_loss=101.0,
            target=89.0,
            risk_per_share=4.0,
            ref_quantity=12,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()


def test_persist_resumes_safely_across_restart_without_duplicate_signals(monkeypatch) -> None:
    import app.services.scanner as scanner_mod

    monkeypatch.setattr(scanner_mod, "compute_data_freshness", lambda *_a, **_kw: ("LIVE", 30))
    db = _make_session()
    prior = date(2026, 12, 22)
    day = date(2026, 12, 23)
    stock = StockRecord(
        symbol="RELIANCE",
        yahoo_symbol="RELIANCE.NS",
        company_name="Reliance Industries",
        price=1023.0,
        mc_rank=1,
        in_current_source=True,
        in_nifty500=True,
        in_nifty100=True,
        session_date=day,
    )
    db.add(stock)
    db.commit()

    # Build warmup + bullish FVG (waiting state first)
    warmup = [
        {
            "timestamp": datetime(prior.year, prior.month, prior.day, 12, 0, tzinfo=IST) + timedelta(minutes=5 * i),
            "open": 1000.0,
            "high": 1002.0,
            "low": 998.0,
            "close": 1000.0,
            "volume": 1000.0,
        }
        for i in range(25)
    ]
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=IST)
    phase1_bars = warmup + [
        {"timestamp": t(9, 15), "open": 1000, "high": 1008, "low": 992, "close": 1002, "volume": 1000},
        {"timestamp": t(9, 20), "open": 1002, "high": 1010, "low": 991, "close": 999, "volume": 1000},
        {"timestamp": t(9, 25), "open": 999, "high": 1009, "low": 990, "close": 1000, "volume": 1000},
        {"timestamp": t(9, 30), "open": 1002, "high": 1010, "low": 998, "close": 1008, "volume": 1000},
        {"timestamp": t(9, 35), "open": 1008, "high": 1022, "low": 1007, "close": 1020, "volume": 2000},
        {"timestamp": t(9, 40), "open": 1020, "high": 1026, "low": 1015, "close": 1024, "volume": 1000},
    ]

    svc1 = ScannerService()
    svc1.yahoo.is_data_stale = lambda *_a, **_kw: False  # simulate live session candle freshness
    df1 = pd.DataFrame(phase1_bars)
    res1 = evaluate_strategy(df1)
    svc1.persist_symbol_result(db, stock, "5m", df1, res1, session_date=day)
    db.commit()

    st1 = db.query(ScannerStateRecord).filter_by(symbol="RELIANCE", timeframe="5m", session_date=day).one()
    assert st1.signal == "WAITING"
    assert st1.active_setup_dir == 1
    assert st1.fvg_top == 1015.0
    assert st1.fvg_bottom == 1010.0

    # Simulate worker restart: fresh ScannerService instance + retest candle arrives + re-run twice
    svc2 = ScannerService()
    svc2.yahoo.is_data_stale = lambda *_a, **_kw: False  # simulate live session candle freshness
    phase2_bars = phase1_bars + [
        {"timestamp": t(9, 45), "open": 1016, "high": 1025, "low": 1013, "close": 1023, "volume": 1200},
    ]
    df2 = pd.DataFrame(phase2_bars)
    res2 = evaluate_strategy(df2)
    svc2.persist_symbol_result(db, stock, "5m", df2, res2, session_date=day)
    db.commit()
    svc2.persist_symbol_result(db, stock, "5m", df2, res2, session_date=day)
    db.commit()

    st2 = db.query(ScannerStateRecord).filter_by(symbol="RELIANCE", timeframe="5m", session_date=day).one()
    assert st2.signal == "BUY"
    assert st2.traded is True
    assert db.query(ConfirmedSignalRecord).count() == 1
    assert db.query(CandleRecord).filter_by(symbol="RELIANCE", session_date=day).count() == 7
