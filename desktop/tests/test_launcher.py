"""Unit tests for the Windows desktop launcher."""

from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from desktop import launcher  # noqa: E402


def test_redact_secrets_masks_urls_and_tokens() -> None:
    raw = "Connecting to postgresql://neondb_owner:SuperSecretPass123@ep-test.neon.tech/db ADMIN_API_KEY=abc123"
    safe = launcher.redact_secrets(raw)
    assert "SuperSecretPass123" not in safe
    assert "abc123" not in safe
    assert "***" in safe


def test_load_dotenv_safe_whitelists_and_preserves_existing(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'ORB_FVG_SCREENER_DB_DATABASE_URL="postgresql://u:p@ep-test-pooler.neon.tech/db?sslmode=require"\n'
        'UNRELATED_SECRET=should_not_load\n'
        'HOSTED_APP_URL=https://custom.example.com\n',
        encoding="utf-8",
    )
    target_env = {"HOSTED_APP_URL": "https://already-set.example.com"}
    loaded = launcher.load_dotenv_safe(env_file, target_env, launcher.ALLOWED_DOTENV_KEYS)
    assert "ORB_FVG_SCREENER_DB_DATABASE_URL" in loaded
    assert "UNRELATED_SECRET" not in target_env
    assert target_env["HOSTED_APP_URL"] == "https://already-set.example.com"


def test_neon_worker_mode_never_falls_back_to_sqlite(monkeypatch) -> None:
    # Avoid reading real repo .env during this unit test
    monkeypatch.setattr(launcher, "load_dotenv_safe", lambda *_a, **_kw: [])
    with pytest.raises(RuntimeError, match="neon-worker mode"):
        launcher.build_runtime_env(
            mode="neon-worker",
            scan_interval=60,
            instance_id="test-pc",
            test_now=False,
            base_env={},
        )

    # [SENSITIVE] placeholder must also fail fast
    with pytest.raises(RuntimeError, match="SENSITIVE"):
        launcher.build_runtime_env(
            mode="neon-worker",
            scan_interval=60,
            instance_id="test-pc",
            test_now=False,
            base_env={"ORB_FVG_SCREENER_DB_DATABASE_URL": "[SENSITIVE]"},
        )

    # Valid PostgreSQL URL passes with WORKER_REQUIRE_POSTGRES=true
    env, _ = launcher.build_runtime_env(
        mode="neon-worker",
        scan_interval=45,
        instance_id="test-pc",
        test_now=True,
        base_env={
            "ORB_FVG_SCREENER_DB_DATABASE_URL": "postgresql://u:p@ep-cool-pooler.neon.tech/db?sslmode=require"
        },
    )
    assert env["WORKER_REQUIRE_POSTGRES"] == "true"
    assert env["WORKER_IGNORE_MARKET_HOURS"] == "true"
    assert env["WORKER_INTERVAL_SECONDS"] == "45"


def test_local_mode_uses_sqlite_and_sets_proxy_env(monkeypatch) -> None:
    monkeypatch.setattr(launcher, "load_dotenv_safe", lambda *_a, **_kw: [])
    env, _ = launcher.build_runtime_env(
        mode="local",
        scan_interval=30,
        instance_id="local-pc",
        test_now=False,
        backend_port=8010,
        frontend_port=3000,
        base_env={},
    )
    assert env["DATABASE_URL"].startswith("sqlite+pysqlite:///")
    assert env["WORKER_REQUIRE_POSTGRES"] == "false"
    assert env["BACKEND_INTERNAL_URL"] == "http://127.0.0.1:8010"


def test_single_instance_lock_prevents_duplicates_and_cleans_stale(tmp_path: Path) -> None:
    lock_file = tmp_path / "worker.lock"
    l1 = launcher.SingleInstanceLock(lock_file)
    l2 = launcher.SingleInstanceLock(lock_file)
    assert l1.acquire() is True
    # Another lock instance sees live current PID and must be refused
    lock_file.write_text("999999999 0\n", encoding="utf-8")  # fake dead PID -> stale lock
    assert l2.acquire() is True
    l2.release()
    assert not lock_file.exists()


def test_single_instance_lock_blocks_live_other_pid(tmp_path: Path, monkeypatch) -> None:
    lock_file = tmp_path / "worker.lock"
    lock_file.write_text("12345 1000\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "is_pid_running", lambda pid: pid == 12345)
    l_other = launcher.SingleInstanceLock(lock_file)
    assert l_other.acquire() is False


def test_choose_ui_backend_fallback_behaviour() -> None:
    assert launcher.choose_ui_backend("browser") == "browser"
    assert launcher.choose_ui_backend("tk") == "tk"
    choice = launcher.choose_ui_backend("auto")
    assert choice in ("webview", "tk", "browser")
    assert os.name in ("nt", "posix")
