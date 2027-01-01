"""Pre-deployment tests: stale/historical signal guard, FVG Priority sort, worker lease, Postgres DDL."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sys

import pandas as pd
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

from app.config import Settings
from app.db import Base, build_engine, init_db
from app.models import ConfirmedSignalRecord, ScannerStateRecord, StockRecord, WorkerHeartbeatRecord
from app.services.scanner import ScannerService
from app.strategy.engine import evaluate_strategy
from app.time_utils import IST, now_ist

# Allow importing worker module
_WORKER_DIR = Path(__file__).resolve().parents[2] / "worker"
if str(_WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(_WORKER_DIR))
import worker as worker_mod  # noqa: E402


def _make_session():
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_historical_or_stale_candles_never_insert_confirmed_live_signals() -> None:
    db = _make_session()
    prior_warmup = date(2026, 12, 21)
    hist_day = date(2026, 12, 22)
    today = date(2026, 12, 27)

    stock = StockRecord(
        symbol="INFY",
        yahoo_symbol="INFY.NS",
        company_name="Infosys Ltd",
        price=1500.0,
        mc_rank=1,
        in_current_source=True,
        in_nifty500=True,
        in_nifty100=True,
        session_date=today,
    )
    db.add(stock)
    db.commit()

    warmup = [
        {
            "timestamp": datetime(prior_warmup.year, prior_warmup.month, prior_warmup.day, 12, 0, tzinfo=IST)
            + timedelta(minutes=5 * i),
            "open": 1000.0,
            "high": 1002.0,
            "low": 998.0,
            "close": 1000.0,
            "volume": 1000.0,
        }
        for i in range(25)
    ]
    t = lambda h, m: datetime(hist_day.year, hist_day.month, hist_day.day, h, m, tzinfo=IST)
    bars = warmup + [
        {"timestamp": t(9, 15), "open": 1000, "high": 1008, "low": 992, "close": 1002, "volume": 1000},
        {"timestamp": t(9, 20), "open": 1002, "high": 1010, "low": 991, "close": 999, "volume": 1000},
        {"timestamp": t(9, 25), "open": 999, "high": 1009, "low": 990, "close": 1000, "volume": 1000},
        {"timestamp": t(9, 30), "open": 1002, "high": 1010, "low": 998, "close": 1008, "volume": 1000},
        {"timestamp": t(9, 35), "open": 1008, "high": 1022, "low": 1007, "close": 1020, "volume": 2000},
        {"timestamp": t(9, 40), "open": 1020, "high": 1026, "low": 1015, "close": 1024, "volume": 1000},
        {"timestamp": t(9, 45), "open": 1016, "high": 1025, "low": 1013, "close": 1023, "volume": 1200},
    ]
    df = pd.DataFrame(bars)
    res = evaluate_strategy(df)
    svc = ScannerService()
    st = svc.persist_symbol_result(db, stock, "5m", df, res, session_date=today)
    db.commit()

    assert st.data_stale is True
    assert db.query(ConfirmedSignalRecord).count() == 0

    # Even if session_date == hist_day, candles are far older than 600s -> MUST be stale & NOT recorded!
    st2 = svc.persist_symbol_result(db, stock, "5m", df, res, session_date=hist_day)
    db.commit()
    assert st2.data_stale is True
    assert db.query(ConfirmedSignalRecord).count() == 0


def test_fvg_priority_sort_order_exact() -> None:
    from app.api.routes import _sort_rows
    from app.schemas import ScannerRow

    def make_row(
        symbol: str,
        rank: int,
        signal: str,
        orb: str = "NONE",
        fvg: str = "NONE",
        retest: str = "NONE",
        rvol: float | None = None,
        live: bool = False,
    ) -> ScannerRow:
        return ScannerRow(
            symbol=symbol,
            yahoo_symbol=f"{symbol}.NS",
            company_name=symbol,
            mc_rank=rank,
            price=500.0,
            pct_change=1.0,
            volume=100000,
            volume_multiple=2.0,
            in_current_source=True,
            in_nifty500=True,
            in_nifty100=False,
            orb_high=505.0,
            orb_low=495.0,
            orb_complete=True,
            orb_breakout=orb,
            fvg_state=fvg,
            retest_state=retest,
            volume_confirm="CONFIRMED" if rvol else "NA",
            signal=signal,
            signal_mode="LIVE" if live else "HISTORICAL",
            is_actionable_live=live,
            status_reason=None,
            breakout_time=None,
            fvg_confirm_time=None,
            retest_time=None,
            fvg_top=None,
            fvg_bottom=None,
            rvol=rvol,
            vwap=500.0,
            reference_price=None,
            stop_loss=None,
            target=None,
            ref_quantity=None,
            traded=signal in ("BUY", "SELL"),
            eod_closed=False,
            last_candle_time=now_ist(),
            data_stale=not live,
            data_error=None,
            updated_at=now_ist(),
        )

    rows = [
        make_row("EXP_STK", 1, "EXPIRED"),
        make_row("HIST_BUY", 2, "BUY", orb="BULLISH", fvg="BULLISH", retest="CONFIRMED", rvol=4.0, live=False),
        make_row("FVG_BEAR_LOW", 3, "WAITING", orb="BEARISH", fvg="BEARISH", retest="WAITING", rvol=1.8),
        make_row("FVG_BULL_HIGH", 4, "WAITING", orb="BULLISH", fvg="BULLISH", retest="WAITING", rvol=3.2),
        make_row("LIVE_SELL", 5, "SELL", orb="BEARISH", fvg="BEARISH", retest="CONFIRMED", rvol=2.5, live=True),
        make_row("BRK_ONLY", 6, "WAITING", orb="BULLISH", fvg="NONE", retest="NONE", rvol=5.0),
        make_row("REJ_STK", 7, "REJECTED"),
    ]
    ordered = [r.symbol for r in _sort_rows(rows, "fvg_priority")]
    assert ordered == [
        "FVG_BULL_HIGH",
        "FVG_BEAR_LOW",
        "LIVE_SELL",
        "HIST_BUY",
        "BRK_ONLY",
        "EXP_STK",
        "REJ_STK",
    ]


def test_worker_lease_prevents_duplicate_instances_and_allows_restart() -> None:
    db = _make_session()
    assert worker_mod._acquire_or_renew_lease(db, "worker-a", status="RUNNING") is True
    # Active lease prevents duplicate instance
    assert worker_mod._acquire_or_renew_lease(db, "worker-b", status="RUNNING") is False
    # Same instance can renew
    assert worker_mod._acquire_or_renew_lease(db, "worker-a", status="SCANNING") is True
    # Graceful release lets restarted worker acquire immediately
    worker_mod._update_heartbeat(db, "worker-a", status="STOPPED", release_lease=True)
    assert worker_mod._acquire_or_renew_lease(db, "worker-b", status="RUNNING") is True
    hb = db.get(WorkerHeartbeatRecord, worker_mod.WORKER_NAME)
    assert hb is not None and hb.instance_id == "worker-b"


def test_postgresql_neon_ddl_and_url_normalization() -> None:
    # 1. Verify default falls back to local SQLite when no DB env vars are set
    s_default = Settings(_env_file=None)
    assert s_default.database_url_source == "LOCAL_SQLITE_DEFAULT"
    assert s_default.normalized_database_url.startswith("sqlite+pysqlite:///")

    # 2. Verify Neon Vercel-prefixed env vars (ORB_FVG_SCREENER_DB_*) are picked up
    s_prefixed = Settings(
        _env_file=None,
        ORB_FVG_SCREENER_DB_DATABASE_URL="postgresql://dummy_user:dummy_pass@ep-cool-pooler.neon.tech/neondb?sslmode=require",
        ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED="postgres://dummy_user:dummy_pass@ep-cool.neon.tech/neondb",
    )
    assert s_prefixed.database_url_source == "ORB_FVG_SCREENER_DB_DATABASE_URL"
    assert s_prefixed.normalized_database_url.startswith("postgresql+psycopg://")
    assert "sslmode=require" in s_prefixed.normalized_database_url
    assert s_prefixed.normalized_unpooled_url is not None
    assert s_prefixed.normalized_unpooled_url.startswith("postgresql+psycopg://")
    # Missing sslmode on *.neon.tech host is automatically added
    assert "sslmode=require" in s_prefixed.normalized_unpooled_url

    # 3. Verify explicit DATABASE_URL takes precedence over prefixed var, and blank DATABASE_URL falls back
    s_override = Settings(
        _env_file=None,
        DATABASE_URL="postgres://u:p@ep-explicit.neon.tech/db?sslmode=require",
        ORB_FVG_SCREENER_DB_DATABASE_URL="postgresql://u2:p2@ep-prefixed-pooler.neon.tech/db?sslmode=require",
    )
    assert s_override.database_url_source == "DATABASE_URL"
    assert "ep-explicit.neon.tech" in s_override.normalized_database_url

    s_blank = Settings(
        _env_file=None,
        DATABASE_URL="   ",
        ORB_FVG_SCREENER_DB_DATABASE_URL="postgresql://u2:p2@ep-prefixed-pooler.neon.tech/db?sslmode=require&channel_binding=require",
    )
    assert s_blank.database_url_source == "ORB_FVG_SCREENER_DB_DATABASE_URL"
    assert "channel_binding=require" in s_blank.normalized_database_url

    # 4. Verify engine initializes cleanly (no real TCP connection made) for Neon pooled & unpooled URLs
    pooled_eng = build_engine(s_prefixed.normalized_database_url)
    assert pooled_eng.dialect.name == "postgresql"
    assert pooled_eng.dialect.driver == "psycopg"
    assert pooled_eng.pool._pre_ping is True
    assert pooled_eng.pool.size() == 5
    pooled_eng.dispose()

    unpooled_eng = build_engine(s_prefixed.normalized_unpooled_url)
    assert unpooled_eng.dialect.name == "postgresql"
    unpooled_eng.dispose()

    # 5. Compile EVERY table, unique constraint, and index with PostgreSQL dialect
    pg_dialect = postgresql.dialect()
    compiled_tables = []
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=pg_dialect))
        assert f"CREATE TABLE {table.name}" in ddl
        compiled_tables.append(table.name)
        for idx in table.indexes:
            idx_ddl = str(CreateIndex(idx).compile(dialect=pg_dialect))
            assert idx_ddl.startswith("CREATE INDEX") or idx_ddl.startswith("CREATE UNIQUE INDEX")
    expected = {
        "stocks",
        "candles",
        "orb_levels",
        "fvg_setups",
        "scanner_states",
        "confirmed_signals",
        "worker_heartbeat",
        "app_settings",
    }
    assert expected.issubset(set(compiled_tables))


def test_data_freshness_labels_live_delayed_stale() -> None:
    from app.time_utils import compute_data_freshness

    # Same-day 5m candle that opened 10:00 and closed 10:05
    bar_open = datetime(2026, 12, 23, 10, 0, tzinfo=IST)
    # 10:07 -> 120s delay since 10:05 close -> LIVE
    label, delay = compute_data_freshness(bar_open, "5m", stale_seconds=600, reference_now=datetime(2026, 12, 23, 10, 7, tzinfo=IST))
    assert label == "LIVE" and delay == 120

    # 10:13 -> 480s delay since 10:05 close (> 390s live, <= 600s stale) -> DELAYED
    label, delay = compute_data_freshness(bar_open, "5m", stale_seconds=600, reference_now=datetime(2026, 12, 23, 10, 13, tzinfo=IST))
    assert label == "DELAYED" and delay == 480

    # 10:20 -> 900s delay (> 600s stale) -> STALE
    label, delay = compute_data_freshness(bar_open, "5m", stale_seconds=600, reference_now=datetime(2026, 12, 23, 10, 20, tzinfo=IST))
    assert label == "STALE" and delay == 900

    # Prior trading day -> always STALE
    label, delay = compute_data_freshness(bar_open, "5m", stale_seconds=600, reference_now=datetime(2026, 12, 24, 9, 20, tzinfo=IST))
    assert label == "STALE" and delay is not None and delay > 80000

    # Missing candle timestamp -> STALE, None
    label, delay = compute_data_freshness(None, "5m", stale_seconds=600)
    assert label == "STALE" and delay is None


def test_sqlite_wal_and_default_path_shared(tmp_path: Path) -> None:
    from sqlalchemy import text
    from app.config import _DEFAULT_SQLITE_URL

    assert "backend/orb_fvg_screener.db" in _DEFAULT_SQLITE_URL
    db_file = tmp_path / "test_wal.db"
    engine = build_engine(f"sqlite+pysqlite:///{db_file.as_posix()}")
    init_db(engine)
    with engine.connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
        assert str(mode).lower() == "wal"


def test_worker_require_postgres_blocks_sqlite_and_logs_safely(caplog) -> None:
    import logging
    import pytest

    # 1. Missing DB env var (LOCAL_SQLITE_DEFAULT) -> MUST raise RuntimeError
    cfg_default = Settings(_env_file=None, WORKER_REQUIRE_POSTGRES=True)
    sqlite_eng = build_engine("sqlite+pysqlite:///:memory:")
    with pytest.raises(RuntimeError, match="WORKER_REQUIRE_POSTGRES=true"):
        worker_mod.validate_database_target(cfg_default, engine=sqlite_eng)

    # 2. Explicit sqlite:// URL -> MUST raise RuntimeError
    cfg_sqlite = Settings(
        _env_file=None,
        DATABASE_URL="sqlite+pysqlite:///./local.db",
        WORKER_REQUIRE_POSTGRES=True,
    )
    with pytest.raises(RuntimeError, match="WORKER_REQUIRE_POSTGRES=true"):
        worker_mod.validate_database_target(cfg_sqlite, engine=sqlite_eng)

    # 3. Neon prefixed PostgreSQL URL with mocked healthy connection -> passes and logs NO secrets
    dummy_secret = "SUPER_SECRET_PASSWORD_DO_NOT_LOG"
    cfg_neon = Settings(
        _env_file=None,
        ORB_FVG_SCREENER_DB_DATABASE_URL=f"postgresql://dummy_user:{dummy_secret}@ep-cool-pooler.neon.tech/neondb?sslmode=require",
        WORKER_REQUIRE_POSTGRES=True,
    )

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, _stmt):
            return 1

    class _FakeDialect:
        name = "postgresql"

    class _FakeEngine:
        dialect = _FakeDialect()

        def connect(self):
            return _FakeConn()

    caplog.clear()
    with caplog.at_level(logging.INFO):
        src, dialect, connected = worker_mod.validate_database_target(cfg_neon, engine=_FakeEngine())
    assert src == "ORB_FVG_SCREENER_DB_DATABASE_URL"
    assert dialect == "postgresql"
    assert connected is True
    log_text = caplog.text
    assert "ORB_FVG_SCREENER_DB_DATABASE_URL" in log_text
    assert "postgresql" in log_text
    assert "PostgreSQL connected: True" in log_text
    assert dummy_secret not in log_text
    assert "dummy_user" not in log_text
