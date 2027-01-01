"""Windows desktop application launcher for ORB + FVG Retest & Momentum Expansion Screener.

Architecture (Option C):
- Primary UI: native desktop window via `pywebview` (WebView2 on Windows) displaying the
  existing Next.js dashboard (hosted Vercel URL in `neon-worker` mode, or local Next.js in `local` mode).
- Fallback UI: built-in `tkinter` control window + system default browser (requires zero extra pip packages).

Modes:
- `neon-worker` (DEFAULT): Enforces `WORKER_REQUIRE_POSTGRES=true` (NEVER silently falls back to SQLite),
  validates PostgreSQL connectivity, starts ONLY `worker/worker.py` against Neon PostgreSQL, and opens the
  hosted Next.js dashboard (`HOSTED_APP_URL`).
- `local` (OPTIONAL): Uses local SQLite WAL (`backend/orb_fvg_screener.db`), launches FastAPI backend,
  `worker/worker.py`, and Next.js frontend locally.

Safety guarantees:
- Credentials are loaded strictly from environment / `.env` (never hardcoded or logged).
- An OS-level single-instance lock (`desktop/runtime/worker.lock`) prevents duplicate desktop/worker processes
  alongside the existing Neon `worker_heartbeat` database lease.
- On exit/window close, child processes are stopped cleanly and any owned Neon worker lease is released.
"""

from __future__ import annotations

import argparse
import ctypes
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Literal

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
WORKER_SCRIPT = REPO_ROOT / "worker" / "worker.py"
RUNTIME_DIR = REPO_ROOT / "desktop" / "runtime"
LOGS_DIR = REPO_ROOT / "logs"
LOCK_FILE = RUNTIME_DIR / "worker.lock"

DesktopMode = Literal["neon-worker", "local"]
UiMode = Literal["auto", "webview", "tk", "browser"]

ALLOWED_DOTENV_KEYS = (
    "DATABASE_URL",
    "DATABASE_URL_UNPOOLED",
    "ORB_FVG_SCREENER_DB_DATABASE_URL",
    "ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED",
    "DEFAULT_TIMEFRAME",
    "MIN_PRICE",
    "MAX_PRICE",
    "STALE_DATA_SECONDS",
    "DELAYED_DATA_SECONDS",
    "WORKER_INTERVAL_SECONDS",
    "WORKER_OFF_HOURS_SLEEP_SECONDS",
    "WORKER_INSTANCE_ID",
    "DESKTOP_MODE",
    "HOSTED_APP_URL",
)

FALLBACK_ENV_LOCAL_KEYS = (
    "DATABASE_URL",
    "DATABASE_URL_UNPOOLED",
    "ORB_FVG_SCREENER_DB_DATABASE_URL",
    "ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED",
)

_SECRET_URL_RE = re.compile(r"(postgres(?:ql)?(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)", re.IGNORECASE)
_SENSITIVE_KV_RE = re.compile(r"(ADMIN_API_KEY|PGPASSWORD|TOKEN|PASSWORD|SECRET)\s*=\s*\S+", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Redact credentials, passwords, or tokens before displaying/logging any line."""
    redacted = _SECRET_URL_RE.sub(r"\1***\3", text)
    redacted = _SENSITIVE_KV_RE.sub(r"\1=***", redacted)
    return redacted


def setup_logger() -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / "desktop.log"
    logger = logging.getLogger("orb_fvg_desktop")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s [desktop] %(message)s")
    fh = RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def load_dotenv_safe(
    path: Path,
    env: dict[str, str],
    allowed_keys: tuple[str, ...],
) -> list[str]:
    """Load whitelisted keys from a dotenv file into `env` without overwriting existing values.

    Returns ONLY the list of loaded variable names (never values).
    """
    loaded: list[str] = []
    if not path.exists():
        return loaded
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        if key not in allowed_keys:
            continue
        if env.get(key, "").strip():
            continue
        val = v.strip()
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1].strip()
        if val:
            env[key] = val
            loaded.append(key)
    return loaded


def is_pid_running(pid: int) -> bool:
    """Return True if a process with `pid` is currently alive on Windows/POSIX."""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle == 0:
            return False
        exit_code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        ctypes.windll.kernel32.CloseHandle(handle)
        STILL_ACTIVE = 259
        return bool(ok) and exit_code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class SingleInstanceLock:
    """File-based lock preventing duplicate desktop/worker launches on the same machine."""

    def __init__(self, lock_path: Path = LOCK_FILE) -> None:
        self.lock_path = lock_path
        self.acquired = False

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            try:
                existing_pid = int(self.lock_path.read_text(encoding="utf-8").strip().split()[0])
            except Exception:
                existing_pid = 0
            if existing_pid > 0 and is_pid_running(existing_pid):
                return False
            # Stale lock file from a crashed process — remove safely
            try:
                self.lock_path.unlink()
            except OSError:
                pass
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"{os.getpid()} {int(time.time())}\n")
            self.acquired = True
            return True
        except FileExistsError:
            return False

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            if self.lock_path.exists():
                self.lock_path.unlink()
        except OSError:
            pass
        self.acquired = False


def find_available_port(preferred: int = 8000, fallbacks: tuple[int, ...] = (8010, 8020, 8030)) -> int:
    for port in (preferred, *fallbacks):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def resolve_python_executable() -> str:
    venv_py = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


def resolve_uvicorn_executable() -> str:
    venv_uv = REPO_ROOT / ".venv" / "Scripts" / "uvicorn.exe"
    if venv_uv.exists():
        return str(venv_uv)
    return "uvicorn"


def _has_real_postgres_url(env: dict[str, str]) -> tuple[bool, str]:
    """Check if a usable PostgreSQL URL is configured (never prints the URL)."""
    for key in ("DATABASE_URL", "ORB_FVG_SCREENER_DB_DATABASE_URL"):
        val = (env.get(key) or "").strip()
        if not val:
            continue
        if "[SENSITIVE]" in val.upper():
            return False, f"{key} contains [SENSITIVE] placeholder"
        if val.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            return True, key
        return False, f"{key} is not a PostgreSQL URL"
    return False, "No PostgreSQL URL configured (DATABASE_URL / ORB_FVG_SCREENER_DB_DATABASE_URL missing)"


def build_runtime_env(
    mode: DesktopMode,
    scan_interval: int,
    instance_id: str,
    test_now: bool,
    backend_port: int | None = None,
    frontend_port: int | None = None,
    base_env: dict[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Prepare isolated subprocess env without mutating system environment variables."""
    env = dict(base_env if base_env is not None else os.environ)
    loaded_keys = load_dotenv_safe(REPO_ROOT / ".env", env, ALLOWED_DOTENV_KEYS)
    loaded_keys += load_dotenv_safe(REPO_ROOT / ".env.local", env, FALLBACK_ENV_LOCAL_KEYS)

    env["WORKER_INTERVAL_SECONDS"] = str(max(15, int(scan_interval)))
    env["WORKER_INSTANCE_ID"] = instance_id
    env["WORKER_IGNORE_MARKET_HOURS"] = "true" if test_now else "false"

    if mode == "neon-worker":
        # Strict guard: NEVER fall back to SQLite in neon-worker mode
        env["WORKER_REQUIRE_POSTGRES"] = "true"
        ok, detail = _has_real_postgres_url(env)
        if not ok:
            raise RuntimeError(
                f"Cannot start in neon-worker mode: {detail}. "
                "Configure ORB_FVG_SCREENER_DB_DATABASE_URL in .env or launch with --mode local."
            )
    else:
        db_path = (BACKEND_DIR / "orb_fvg_screener.db").as_posix()
        env["DATABASE_URL"] = f"sqlite+pysqlite:///{db_path}"
        env["WORKER_REQUIRE_POSTGRES"] = "false"
        if backend_port and frontend_port:
            env["BACKEND_INTERNAL_URL"] = f"http://127.0.0.1:{backend_port}"
            env["CORS_ORIGINS"] = f"http://localhost:{frontend_port},http://127.0.0.1:{frontend_port}"

    return env, sorted(set(loaded_keys))


def choose_ui_backend(requested: UiMode = "auto") -> Literal["webview", "tk", "browser"]:
    """Choose the best available UI backend (Option C: pywebview primary -> tk/browser fallback)."""
    if requested == "browser":
        return "browser"
    if requested == "tk":
        return "tk"
    try:
        import webview  # noqa: F401
        return "webview"
    except Exception:
        if requested == "webview":
            return "tk"
        try:
            import tkinter  # noqa: F401
            return "tk"
        except Exception:
            return "browser"


def _release_db_lease_best_effort(env: dict[str, str], instance_id: str, logger: logging.Logger) -> None:
    """Best-effort DB lease release if a child worker exited before releasing it itself."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    old_db = os.environ.get("DATABASE_URL")
    old_neon = os.environ.get("ORB_FVG_SCREENER_DB_DATABASE_URL")
    try:
        if env.get("DATABASE_URL"):
            os.environ["DATABASE_URL"] = env["DATABASE_URL"]
        if env.get("ORB_FVG_SCREENER_DB_DATABASE_URL"):
            os.environ["ORB_FVG_SCREENER_DB_DATABASE_URL"] = env["ORB_FVG_SCREENER_DB_DATABASE_URL"]
        from sqlalchemy import text
        from app.config import get_settings
        from app.db import build_engine
        from app.time_utils import now_ist

        get_settings.cache_clear()
        cfg = get_settings()
        eng = build_engine(cfg.normalized_database_url)
        try:
            with eng.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE worker_heartbeat "
                        "SET status='STOPPED', lease_until=:now, last_heartbeat_at=:now, "
                        "message='Desktop launcher released lease on shutdown' "
                        "WHERE worker_name='orb-fvg-scanner-worker' AND instance_id=:iid"
                    ),
                    {"now": now_ist(), "iid": instance_id},
                )
            logger.info("Released worker lease in %s for instance_id=%s", eng.dialect.name, instance_id)
        finally:
            eng.dispose()
    except Exception as exc:
        logger.warning("Best-effort lease release skipped (%s)", type(exc).__name__)
    finally:
        if old_db is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db
        if old_neon is None:
            os.environ.pop("ORB_FVG_SCREENER_DB_DATABASE_URL", None)
        else:
            os.environ["ORB_FVG_SCREENER_DB_DATABASE_URL"] = old_neon


@dataclass
class ManagedServices:
    mode: DesktopMode
    env: dict[str, str]
    instance_id: str
    dashboard_url: str
    logger: logging.Logger
    backend_port: int | None = None
    frontend_port: int | None = None
    processes: list[tuple[str, subprocess.Popen]] = field(default_factory=list)
    log_lines: list[str] = field(default_factory=list)
    on_log: Callable[[str], None] | None = None
    _stop_lock: threading.Lock = field(default_factory=threading.Lock)
    _stop_done: bool = False

    def _emit(self, name: str, msg: str) -> None:
        safe = redact_secrets(msg.rstrip())
        if not safe or "DeprecationWarning" in safe or "last_rows_same_interval" in safe:
            return
        line = f"[{name}] {safe}"
        self.logger.info("%s", line)
        self.log_lines.append(line)
        if len(self.log_lines) > 250:
            self.log_lines = self.log_lines[-250:]
        if self.on_log:
            try:
                self.on_log(line)
            except Exception:
                pass

    def _pump_stdout(self, name: str, proc: subprocess.Popen) -> None:
        if not proc.stdout:
            return
        for raw in proc.stdout:
            self._emit(name, raw)

    def _spawn(self, name: str, cmd: list[str], cwd: Path) -> subprocess.Popen:
        kwargs: dict = {
            "cwd": str(cwd),
            "env": self.env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.Popen(cmd, **kwargs)
        self.processes.append((name, proc))
        t = threading.Thread(target=self._pump_stdout, args=(name, proc), daemon=True)
        t.start()
        return proc

    def wait_http(self, url: str, timeout_s: int = 35) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=2) as resp:
                    if 200 <= resp.status < 500:
                        return True
            except Exception:
                time.sleep(0.6)
        return False

    def start(self) -> None:
        py_exe = resolve_python_executable()
        if self.mode == "local":
            assert self.backend_port and self.frontend_port
            uv_exe = resolve_uvicorn_executable()
            self._emit("launcher", f"Starting local FastAPI backend on http://127.0.0.1:{self.backend_port}")
            self._spawn(
                "backend",
                [uv_exe, "main:app", "--host", "127.0.0.1", "--port", str(self.backend_port)],
                BACKEND_DIR,
            )
            if not self.wait_http(f"http://127.0.0.1:{self.backend_port}/api/health", timeout_s=30):
                self._emit("launcher", "Warning: backend /api/health did not respond within 30s.")

            build_id = FRONTEND_DIR / ".next" / "BUILD_ID"
            next_cmd = (
                ["cmd", "/c", "npx", "next", "start", "-p", str(self.frontend_port)]
                if build_id.exists()
                else ["cmd", "/c", "npx", "next", "dev", "-p", str(self.frontend_port)]
            )
            self._emit("launcher", f"Starting local Next.js UI on {self.dashboard_url}")
            self._spawn("frontend", next_cmd, FRONTEND_DIR)
            self.wait_http(self.dashboard_url, timeout_s=45)

        self._emit("launcher", f"Starting scanner worker (mode={self.mode}, instance_id={self.instance_id})")
        self._spawn("worker", [py_exe, str(WORKER_SCRIPT)], REPO_ROOT)

    def stop(self) -> None:
        with self._stop_lock:
            if self._stop_done:
                return
            self._emit("launcher", "Stopping child services gracefully...")
            worker_exited_cleanly = False
            for name, proc in reversed(self.processes):
                if proc.poll() is not None:
                    if name == "worker" and proc.returncode == 0:
                        worker_exited_cleanly = True
                    continue
                try:
                    if os.name == "nt":
                        proc.terminate()
                    else:
                        proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=8)
                    if name == "worker" and proc.returncode == 0:
                        worker_exited_cleanly = True
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if not worker_exited_cleanly:
                _release_db_lease_best_effort(self.env, self.instance_id, self.logger)
            self._stop_done = True
            self._emit("launcher", "All desktop services stopped.")


def run_webview_ui(services: ManagedServices) -> bool:
    """Open the Next.js dashboard inside a native pywebview (WebView2) desktop window."""
    try:
        import webview

        webview.create_window(
            title=f"ORB + FVG Screener ({services.mode})",
            url=services.dashboard_url,
            width=1440,
            height=900,
            min_size=(960, 640),
        )
        storage_dir = RUNTIME_DIR / "webview_profile"
        storage_dir.mkdir(parents=True, exist_ok=True)
        webview.start(private_mode=False, storage_path=str(storage_dir))
        return True
    except Exception as exc:
        services.logger.warning("pywebview unavailable (%s); falling back to tkinter + browser.", exc)
        return False


def run_tkinter_ui(services: ManagedServices) -> None:
    """Built-in tkinter control panel + default browser fallback (zero extra dependencies)."""
    import tkinter as tk
    from tkinter import scrolledtext

    root = tk.Tk()
    root.title(f"ORB + FVG Screener Desktop ({services.mode})")
    root.geometry("760x480")
    root.configure(bg="#0b1220")

    header = tk.Frame(root, bg="#0d1420", padx=12, pady=10)
    header.pack(fill=tk.X)

    tk.Label(
        header,
        text="ORB + FVG RETEST & MOMENTUM SCREENER",
        fg="#f1f5f9",
        bg="#0d1420",
        font=("Segoe UI", 12, "bold"),
    ).pack(anchor="w")
    tk.Label(
        header,
        text=f"Mode: {services.mode}   |   Dashboard: {services.dashboard_url}",
        fg="#38bdf8" if services.mode == "neon-worker" else "#34d399",
        bg="#0d1420",
        font=("Segoe UI", 9),
    ).pack(anchor="w", pady=(2, 0))

    btn_bar = tk.Frame(root, bg="#0b1220", padx=12, pady=8)
    btn_bar.pack(fill=tk.X)

    tk.Button(
        btn_bar,
        text="Open Dashboard in Browser",
        command=lambda: webbrowser.open(services.dashboard_url),
        bg="#10b981",
        fg="#052e16",
        relief=tk.FLAT,
        padx=12,
        pady=5,
        font=("Segoe UI", 9, "bold"),
    ).pack(side=tk.LEFT, padx=(0, 8))

    def on_close() -> None:
        services.stop()
        root.destroy()

    tk.Button(
        btn_bar,
        text="Stop Worker & Exit",
        command=on_close,
        bg="#334155",
        fg="#f8fafc",
        relief=tk.FLAT,
        padx=12,
        pady=5,
        font=("Segoe UI", 9),
    ).pack(side=tk.RIGHT)

    log_box = scrolledtext.ScrolledText(
        root,
        bg="#070b12",
        fg="#cbd5e1",
        font=("Consolas", 9),
        state=tk.DISABLED,
        borderwidth=0,
    )
    log_box.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

    def refresh_logs() -> None:
        log_box.configure(state=tk.NORMAL)
        log_box.delete("1.0", tk.END)
        log_box.insert(tk.END, "\n".join(services.log_lines[-120:]))
        log_box.see(tk.END)
        log_box.configure(state=tk.DISABLED)
        root.after(1000, refresh_logs)

    root.protocol("WM_DELETE_WINDOW", on_close)
    webbrowser.open(services.dashboard_url)
    root.after(500, refresh_logs)
    root.mainloop()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ORB + FVG Screener Windows Desktop Launcher")
    parser.add_argument("--mode", choices=("neon-worker", "local"), default=None)
    parser.add_argument("--ui", choices=("auto", "webview", "tk", "browser"), default="auto")
    parser.add_argument("--scan-interval", type=int, default=None)
    parser.add_argument("--instance-id", type=str, default=None)
    parser.add_argument("--test-now", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check-only", action="store_true", help="Validate config/lock/UI backend without launching")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logger = setup_logger()

    # Load .env gently to read default DESKTOP_MODE / HOSTED_APP_URL
    preview_env = dict(os.environ)
    load_dotenv_safe(REPO_ROOT / ".env", preview_env, ALLOWED_DOTENV_KEYS)

    mode: DesktopMode = args.mode or preview_env.get("DESKTOP_MODE", "neon-worker").strip().lower()  # type: ignore[assignment]
    if mode not in ("neon-worker", "local"):
        logger.error("Invalid DESKTOP_MODE '%s'. Use 'neon-worker' or 'local'.", mode)
        return 2

    scan_interval = args.scan_interval or int(preview_env.get("WORKER_INTERVAL_SECONDS", "60") or "60")
    instance_id = args.instance_id or preview_env.get("WORKER_INSTANCE_ID", "windows-laptop")
    backend_port = find_available_port(8000) if mode == "local" else None
    frontend_port = find_available_port(3000, (3010, 3020)) if mode == "local" else None
    dashboard_url = (
        preview_env.get("HOSTED_APP_URL", "https://orb-fvg-scanner.vercel.app").strip()
        if mode == "neon-worker"
        else f"http://localhost:{frontend_port}"
    )

    try:
        env, loaded_keys = build_runtime_env(
            mode=mode,
            scan_interval=scan_interval,
            instance_id=instance_id,
            test_now=args.test_now,
            backend_port=backend_port,
            frontend_port=frontend_port,
        )
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 1

    ui_choice = choose_ui_backend(args.ui)
    logger.info(
        "Desktop config OK | mode=%s | ui=%s (requested=%s) | env_keys=%s | dashboard=%s",
        mode,
        ui_choice,
        args.ui,
        ",".join(loaded_keys) if loaded_keys else "none",
        dashboard_url,
    )

    if args.check_only:
        return 0

    lock = SingleInstanceLock()
    if not lock.acquire():
        logger.error(
            "Another ORB-FVG desktop/worker instance is already running (lock: %s). "
            "Close it before starting a duplicate worker.",
            LOCK_FILE,
        )
        return 1

    services = ManagedServices(
        mode=mode,
        env=env,
        instance_id=instance_id,
        dashboard_url=dashboard_url,
        logger=logger,
        backend_port=backend_port,
        frontend_port=frontend_port,
    )

    def _sig_handler(signum: int, _frame) -> None:
        logger.info("Received signal %s; shutting down desktop app...", signum)
        services.stop()
        lock.release()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    try:
        services.start()
        if ui_choice == "webview":
            ok = run_webview_ui(services)
            if not ok:
                run_tkinter_ui(services)
        elif ui_choice == "tk":
            run_tkinter_ui(services)
        else:
            if not args.no_browser:
                webbrowser.open(dashboard_url)
            logger.info("Browser opened at %s. Press Ctrl+C to stop worker and exit.", dashboard_url)
            while True:
                time.sleep(1.0)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        services.stop()
        lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
