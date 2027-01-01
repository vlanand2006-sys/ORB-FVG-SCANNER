"""Tests for FastAPI endpoints and admin auth protection."""

from __future__ import annotations

from datetime import date, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db import build_engine, get_db, init_db
from app.models import ScannerStateRecord, StockRecord
from app.time_utils import IST
from main import create_app


def _build_test_client(admin_key: str = "secret-admin-key"):
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    # Seed one NIFTY 100 BUY stock and one NIFTY 500 WAITING stock
    d = date.today()
    now = datetime(d.year, d.month, d.day, 10, 0, tzinfo=IST)
    with SessionLocal() as db:
        db.add(
            StockRecord(
                symbol="TCS",
                yahoo_symbol="TCS.NS",
                company_name="Tata Consultancy Services",
                price=4100.0,
                pct_change=2.4,
                volume=5000000,
                volume_multiple=3.2,
                mc_rank=1,
                in_current_source=True,
                in_nifty500=True,
                in_nifty100=True,
                session_date=d,
            )
        )
        db.add(
            ScannerStateRecord(
                symbol="TCS",
                timeframe="5m",
                session_date=d,
                company_name="Tata Consultancy Services",
                mc_rank=1,
                price=4100.0,
                pct_change=2.4,
                volume=5000000,
                volume_multiple=3.2,
                in_current_source=True,
                in_nifty500=True,
                in_nifty100=True,
                orb_high=4050.0,
                orb_low=3990.0,
                orb_complete=True,
                orb_breakout="BULLISH",
                fvg_state="BULLISH",
                retest_state="CONFIRMED",
                volume_confirm="CONFIRMED",
                signal="BUY",
                status_reason="RETEST_CONFIRMED",
                fvg_top=4070.0,
                fvg_bottom=4055.0,
                rvol=2.1,
                vwap=4045.0,
                reference_price=4100.0,
                stop_loss=4040.0,
                target=4220.0,
                ref_quantity=8,
                traded=True,
                updated_at=now,
            )
        )
        db.add(
            ScannerStateRecord(
                symbol="GMDCLTD",
                timeframe="5m",
                session_date=d,
                company_name="GMDC Ltd",
                mc_rank=2,
                price=380.0,
                pct_change=4.8,
                volume=9000000,
                volume_multiple=6.5,
                in_current_source=True,
                in_nifty500=True,
                in_nifty100=False,
                orb_high=375.0,
                orb_low=360.0,
                orb_complete=True,
                orb_breakout="BULLISH",
                fvg_state="BULLISH",
                retest_state="WAITING",
                volume_confirm="CONFIRMED",
                signal="WAITING",
                status_reason="AWAITING_RETEST",
                active_setup_dir=1,
                rvol=3.5,
                vwap=370.0,
                updated_at=now,
            )
        )
        db.commit()

    get_settings.cache_clear()
    import os

    os.environ["ADMIN_API_KEY"] = admin_key
    get_settings.cache_clear()

    app = create_app()

    def override_get_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_core_get_endpoints() -> None:
    client = _build_test_client()

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["database_ok"] is True

    r_mkt = client.get("/api/market-status")
    assert r_mkt.status_code == 200
    assert r_mkt.json()["timezone"] == "Asia/Kolkata"

    r_stocks = client.get("/api/stocks?universe=NIFTY500")
    assert r_stocks.status_code == 200
    assert r_stocks.json()["count"] == 1

    r_scan_500 = client.get("/api/scanner?timeframe=5m&universe=NIFTY500&sort=rvol")
    assert r_scan_500.status_code == 200
    data = r_scan_500.json()
    assert data["counts"]["total"] == 2
    # Seeded rows have last_candle_time=None (historical), so they MUST NOT count as live BUY/SELL
    assert data["counts"]["buy"] == 0
    assert data["counts"]["sell"] == 0
    assert data["counts"]["historical_signals"] == 1
    assert data["counts"]["waiting"] == 1
    assert data["rows"][0]["symbol"] == "GMDCLTD"  # higher RVOL (3.5 vs 2.1)
    assert data["rows"][1]["is_actionable_live"] is False
    assert data["rows"][1]["signal_mode"] == "HISTORICAL"

    # Verify new 'fvg_priority' sort puts valid FVG waiting for retest FIRST
    r_fvg = client.get("/api/scanner?timeframe=5m&universe=NIFTY500&sort=fvg_priority")
    assert r_fvg.status_code == 200
    assert r_fvg.json()["rows"][0]["symbol"] == "GMDCLTD"
    assert r_fvg.json()["rows"][0]["fvg_state"] == "BULLISH"
    assert r_fvg.json()["rows"][0]["retest_state"] == "WAITING"

    # Live BUY tab must exclude historical signals
    r_live_buy = client.get("/api/scanner?timeframe=5m&universe=NIFTY500&signal=BUY")
    assert r_live_buy.status_code == 200
    assert len(r_live_buy.json()["rows"]) == 0

    r_scan_100 = client.get("/api/scanner?timeframe=5m&universe=NIFTY100")
    assert r_scan_100.status_code == 200
    assert r_scan_100.json()["counts"]["total"] == 1
    assert r_scan_100.json()["rows"][0]["symbol"] == "TCS"

    r_detail = client.get("/api/stock/TCS?timeframe=5m")
    assert r_detail.status_code == 200
    assert r_detail.json()["row"]["target"] == 4220.0


def test_admin_settings_requires_valid_key() -> None:
    client = _build_test_client(admin_key="super-secret-123")

    unauth = client.put("/api/admin/settings", json={"min_price": 300})
    assert unauth.status_code == 401

    wrong = client.put("/api/admin/settings", json={"min_price": 300}, headers={"X-Admin-Key": "wrong"})
    assert wrong.status_code == 401

    ok = client.put(
        "/api/admin/settings",
        json={"min_price": 300, "max_price": 5000},
        headers={"X-Admin-Key": "super-secret-123"},
    )
    assert ok.status_code == 200
    assert ok.json()["min_price"] == 300
    assert ok.json()["max_price"] == 5000

    bad_range = client.put(
        "/api/admin/settings",
        json={"min_price": 6000, "max_price": 5000},
        headers={"X-Admin-Key": "super-secret-123"},
    )
    assert bad_range.status_code == 400
