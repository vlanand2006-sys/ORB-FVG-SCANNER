"""Continuous background monitoring worker for ORB + FVG Retest (NSE).

Designed for Vercel Daemons (Linux amd64 container) and local/Docker execution.
- Runs scans during NSE market hours (09:15-15:30 IST, Mon-Fri)
- Prevents duplicate worker instances via database lease in `worker_heartbeat`
- Handles SIGTERM/SIGINT gracefully and releases its lease on shutdown
- Resumes safely after restart using persisted PostgreSQL scanner states
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

# Allow running from repo root, /app, or worker/
_HERE = Path(__file__).resolve()
for _candidate in (_HERE.parent.parent / "backend", Path("/app/backend")):
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, init_db, session_scope
from app.models import WorkerHeartbeatRecord
from app.services.scanner import ScannerService
from app.services.settings_service import load_effective_settings
from app.time_utils import ensure_ist, is_nse_market_open, market_status_label, now_ist

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [worker] %(message)s",
)
logger = logging.getLogger("orb_fvg_worker")

WORKER_NAME = "orb-fvg-scanner-worker"
LEASE_SECONDS = 180

_shutting_down = False


def _handle_shutdown(signum: int, _frame) -> None:
    global _shutting_down
    logger.info("Received signal %s; initiating graceful shutdown...", signum)
    _shutting_down = True


def _acquire_or_renew_lease(db: Session, instance_id: str, status: str = "RUNNING") -> bool:
    """Acquire lease if absent/expired/owned by this instance; return False if another live instance owns it."""
    now = now_ist()
    lease_until = now + timedelta(seconds=LEASE_SECONDS)
    hb = db.get(WorkerHeartbeatRecord, WORKER_NAME)
    if hb is None:
        hb = WorkerHeartbeatRecord(
            worker_name=WORKER_NAME,
            instance_id=instance_id,
            status=status,
            lease_until=lease_until,
            last_heartbeat_at=now,
            message="Lease acquired",
        )
        db.add(hb)
        try:
            db.commit()
            return True
        except IntegrityError:
            db.rollback()
            return False

    expired = hb.lease_until is None or ensure_ist(hb.lease_until) <= now
    owned_by_me = hb.instance_id == instance_id
    if not owned_by_me and not expired:
        return False

    hb.instance_id = instance_id
    hb.status = status
    hb.lease_until = lease_until
    hb.last_heartbeat_at = now
    db.commit()
    return True


def _update_heartbeat(
    db: Session,
    instance_id: str,
    *,
    status: str,
    message: str | None = None,
    last_error: str | None = None,
    scan_started: bool = False,
    scan_completed: bool = False,
    symbols_scanned: int | None = None,
    release_lease: bool = False,
) -> None:
    now = now_ist()
    hb = db.get(WorkerHeartbeatRecord, WORKER_NAME)
    if hb is None or hb.instance_id != instance_id:
        return
    hb.status = status
    hb.last_heartbeat_at = now
    hb.lease_until = now if release_lease else (now + timedelta(seconds=LEASE_SECONDS))
    if message is not None:
        hb.message = message
    if last_error is not None:
        hb.last_error = last_error
    if scan_started:
        hb.last_scan_started_at = now
    if scan_completed:
        hb.last_scan_completed_at = now
    if symbols_scanned is not None:
        hb.symbols_scanned = symbols_scanned
    db.commit()


def _interruptible_sleep(seconds: int) -> None:
    deadline = time.monotonic() + max(1, seconds)
    while not _shutting_down and time.monotonic() < deadline:
        time.sleep(min(1.0, max(0.1, deadline - time.monotonic())))


def validate_database_target(cfg, engine=None) -> tuple[str, str, bool]:
    """Validate database target and emit safe, non-secret startup logs.

    Returns (source_var, dialect_name, connected).
    Raises RuntimeError immediately when WORKER_REQUIRE_POSTGRES=true and PostgreSQL is not configured.
    """
    source_var = cfg.database_url_source
    target_engine = engine if engine is not None else get_engine()
    dialect_name = target_engine.dialect.name

    logger.info("Database source variable: %s", source_var)
    logger.info("Database dialect: %s", dialect_name)

    if cfg.worker_require_postgres and (
        source_var == "LOCAL_SQLITE_DEFAULT" or dialect_name != "postgresql"
    ):
        logger.error(
            "PostgreSQL required (WORKER_REQUIRE_POSTGRES=true), but resolved source=%s dialect=%s. "
            "Refusing to fall back to SQLite.",
            source_var,
            dialect_name,
        )
        raise RuntimeError(
            "WORKER_REQUIRE_POSTGRES=true requires DATABASE_URL or "
            "ORB_FVG_SCREENER_DB_DATABASE_URL pointing to PostgreSQL (refusing SQLite fallback)."
        )

    connected = False
    try:
        with target_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        connected = True
    except Exception as exc:
        logger.error(
            "Database connectivity check failed (source=%s, dialect=%s, error_type=%s).",
            source_var,
            dialect_name,
            type(exc).__name__,
        )
        if cfg.worker_require_postgres:
            raise RuntimeError(
                f"PostgreSQL connectivity check failed (source={source_var}, error_type={type(exc).__name__})."
            ) from exc

    logger.info("PostgreSQL connected: %s", connected if dialect_name == "postgresql" else False)
    return source_var, dialect_name, connected


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    cfg = get_settings()
    instance_id = os.environ.get("WORKER_INSTANCE_ID") or f"{os.uname().nodename if hasattr(os, 'uname') else 'local'}-{uuid.uuid4().hex[:8]}"
    logger.info("Starting %s (instance_id=%s)", WORKER_NAME, instance_id)

    validate_database_target(cfg)
    init_db()
    scanner = ScannerService()
    initial_bootstrap_done = False

    while not _shutting_down:
        try:
            with session_scope() as db:
                has_lease = _acquire_or_renew_lease(db, instance_id, status="RUNNING")
                if not has_lease:
                    logger.info("Another active worker holds the lease; standing by.")
                    sleep_s = 60
                else:
                    market_open = is_nse_market_open()
                    should_scan = cfg.worker_ignore_market_hours or market_open or not initial_bootstrap_done
                    if not should_scan:
                        m_label = market_status_label()
                        _update_heartbeat(
                            db,
                            instance_id,
                            status="IDLE_MARKET_CLOSED",
                            message=f"Market status: {m_label}. Sleeping until next check.",
                        )
                        sleep_s = cfg.worker_off_hours_sleep_seconds
                    else:
                        tf = load_effective_settings(db).default_timeframe
                        _update_heartbeat(
                            db,
                            instance_id,
                            status="SCANNING",
                            message=f"Scanning {tf} (market={market_status_label()})",
                            scan_started=True,
                        )
                        summary = scanner.run_full_scan(
                            db,
                            timeframe=tf,
                            force_refresh=True,
                            include_discovery=True,
                        )
                        initial_bootstrap_done = True
                        warn_txt = "; ".join(summary.warnings) if summary.warnings else None
                        _update_heartbeat(
                            db,
                            instance_id,
                            status="RUNNING" if market_open else "IDLE_MARKET_CLOSED",
                            message=(
                                f"Scanned {summary.scanned_count} symbols "
                                f"(BUY={summary.buy_count}, SELL={summary.sell_count}) in {summary.duration_ms}ms"
                            ),
                            last_error=warn_txt,
                            scan_completed=True,
                            symbols_scanned=summary.scanned_count,
                        )
                        logger.info(
                            "Scan complete: discovered=%d scanned=%d buy=%d sell=%d ms=%d warnings=%d",
                            summary.discovered_count,
                            summary.scanned_count,
                            summary.buy_count,
                            summary.sell_count,
                            summary.duration_ms,
                            len(summary.warnings),
                        )
                        sleep_s = (
                            cfg.worker_interval_seconds
                            if (market_open or cfg.worker_ignore_market_hours)
                            else cfg.worker_off_hours_sleep_seconds
                        )
        except Exception as exc:
            logger.exception("Worker loop error: %s", exc)
            try:
                with session_scope() as db:
                    _update_heartbeat(
                        db,
                        instance_id,
                        status="ERROR",
                        last_error=str(exc),
                        message="Retrying after transient error",
                    )
            except Exception:
                pass
            sleep_s = 30

        _interruptible_sleep(sleep_s)

    # Graceful lease release on shutdown
    try:
        with session_scope() as db:
            _update_heartbeat(
                db,
                instance_id,
                status="STOPPED",
                message="Worker stopped gracefully",
                release_lease=True,
            )
    except Exception as exc:
        logger.warning("Failed to update stopped heartbeat: %s", exc)
    logger.info("Worker %s exited cleanly.", instance_id)


if __name__ == "__main__":
    main()
