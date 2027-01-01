# ORB + FVG Retest Screener (NSE)

A standalone, full-stack NSE stock screener implementing the TradingView Pine Script v6 strategy **"ORB + FVG Retest (NSE)"** across **Moneycontrol Volume Shockers** stocks.

> **Disclaimer:** This application is for stock selection and informational signal monitoring **only**. It does not execute orders, connect to any broker, or provide paper-trading execution. Yahoo Finance intraday OHLCV data is **not guaranteed real-time**. Reference prices, stop losses, targets, and quantities are informational calculations based on completed retest candle closes, not executable fills.

---

## Architecture

- **Strategy Engine (`backend/app/strategy/`)**: Exact Python port of the Pine Script v6 rules (`Asia/Kolkata`, `09:15–09:30` ORB, `09:30–14:30` entry window, `15:10–15:30` exit marker, daily reset, session `VWAP(hlc3)`, `ta.sma(volume, 20)[2]` volume baseline with `1.5×` multiplier, exact FVG definitions, 6-candle retest expiry, invalidation rules, and first confirmed setup per symbol per day).
- **Discovery & Market Data (`backend/app/providers/`)**:
  - **Moneycontrol Volume Shockers**: Parses the legitimately accessible public SSR page (`https://www.moneycontrol.com/stocks/market-stats/volume-shockers-nse/`) via `__NEXT_DATA__` (with HTML table fallback). Preserves ranking, deduplicates symbols, and maintains a cumulative intraday watchlist so active setups are never dropped if a stock leaves the latest snapshot. *(Note: the public SSR page currently exposes 50 ranked NIFTY 500 records per snapshot; access restrictions on internal APIs are respected and never bypassed.)*
  - **NSE Universe Tagging**: Official `ind_nifty500list.csv` and `ind_nifty100list.csv` CSVs from `archives.nseindia.com` with TTL caching.
  - **Yahoo Finance OHLCV**: Batched & cached `.NS` candles (`1m`, `5m`, `15m`; default `5m`), filtered strictly to completed candles in `Asia/Kolkata`, with extra lookback days so `ta.sma(volume, 20)[2]` is warmed up before 09:30 AM IST. Surfaces stale-data warnings and never fabricates missing candles.
- **Database (`backend/app/models.py`)**: SQLAlchemy 2.0 PostgreSQL-first schema with unique constraints on:
  - `stocks` (`symbol` unique)
  - `candles` (`symbol, timeframe, timestamp` unique)
  - `orb_levels` (`symbol, timeframe, session_date` unique)
  - `fvg_setups` (`symbol, timeframe, session_date, confirm_time, direction` unique)
  - `scanner_states` (`symbol, timeframe, session_date` unique — persists active setups across restarts)
  - `confirmed_signals` (`symbol, timeframe, session_date` unique — prevents duplicate BUY/SELL signals)
  - `worker_heartbeat` (lease-based singleton lock preventing duplicate workers)
  - `app_settings` (configurable ₹200–₹7,000 price filter and strategy parameters)
- **API (`backend/main.py`, `backend/app/api/routes.py`)**: FastAPI endpoints:
  - `GET /api/health`
  - `GET /api/stocks`
  - `GET /api/scanner`
  - `GET /api/stock/{symbol}`
  - `GET /api/chart/{symbol}`
  - `GET /api/market-status`
  - `GET /api/settings`
  - `POST /api/admin/refresh` (protected via `X-Admin-Key` when `ADMIN_API_KEY` is set)
  - `PUT /api/admin/settings` (protected via `X-Admin-Key` when `ADMIN_API_KEY` is set)
- **Background Worker (`worker/worker.py`)**: Runs during NSE market hours (`09:15–15:30 IST`), updates completed candles and strategy states, handles `SIGTERM`/`SIGINT` gracefully, uses a DB lease to avoid duplicate instances, and resumes safely after restarts.
- **Frontend (`frontend/`)**: Next.js (App Router) + TypeScript + Tailwind CSS + Lightweight Charts v4 dark trading terminal UI with responsive table, KPI filter cards, sorting, stock detail drawer, and mobile-friendly `/stock/[symbol]` chart page.

---

## Windows Desktop Application Setup (Fresh Clone on Another PC)

The desktop launcher lives inside this existing repository under `desktop/` and reuses the existing Next.js dashboard, FastAPI backend, and `worker/worker.py`.

### Prerequisites
- Windows 10/11
- Git
- Python 3.12+
- Node.js 20+
- *(Optional)* Microsoft Edge WebView2 Runtime (preinstalled on Windows 11) + `pywebview` for the native desktop window. If unavailable, the launcher automatically falls back to the built-in `tkinter` control panel + default browser.

### 1. Clone and run one-time setup
```powershell
git clone https://github.com/vlanand2006-sys/ORB-FVG-SCANNER.git
cd ORB-FVG-SCANNER
powershell -ExecutionPolicy Bypass -File .\desktop\setup-windows.ps1
```
*(Pass `-SkipDesktopPip` to skip installing optional `pywebview` and use the built-in `tkinter` + browser fallback.)*

### 2. Configure `.env` (never commit `.env`)
`setup-windows.ps1` copies `.env.example` to `.env` with placeholders only.
- **Default `neon-worker` mode:** Add your pooled Neon PostgreSQL URL to `.env` as:
  ```env
  ORB_FVG_SCREENER_DB_DATABASE_URL=<your-neon-pooled-connection-string>
  ```
  `neon-worker` mode sets `WORKER_REQUIRE_POSTGRES=true` and **never silently falls back to SQLite**.
- **Optional `local` mode:** Leave database URLs blank and pass `-Mode local` to use SQLite WAL offline with local FastAPI + worker + Next.js.

### 3. Desktop icon & shortcut (automatic during setup)
`setup-windows.ps1` automatically creates a Windows Desktop shortcut named **`ORB-FVG Scanner`** using the custom multi-resolution icon at `desktop/assets/orb-fvg-scanner.ico` (source SVG + generator script live in `desktop/assets/`).

- Double-clicking **`ORB-FVG Scanner`** on your Desktop launches `desktop/start-desktop.ps1` in default **`neon-worker`** mode silently (no manual PowerShell required).
- Simply close the desktop window (**×**) to stop the worker gracefully and release the Neon database lease.
- No credentials are stored inside the shortcut or installer scripts.

To create, refresh, or remove the desktop shortcut manually at any time:
```powershell
# Create or update "ORB-FVG Scanner" on your Desktop
powershell -ExecutionPolicy Bypass -File .\desktop\create-shortcut.ps1

# Remove the shortcut
powershell -ExecutionPolicy Bypass -File .\desktop\create-shortcut.ps1 -Remove
```
*(Pass `-SkipShortcut` to `setup-windows.ps1` if you do not want the shortcut created during setup.)*

### 4. Launch from PowerShell (optional)
```powershell
# Default: Neon worker + hosted Next.js dashboard (pywebview -> tkinter/browser fallback)
powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1

# Optional: force tkinter + default browser UI
powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1 -Ui tk

# Optional: local offline SQLite full stack
powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1 -Mode local

# Optional: validate config/lock/UI without starting background processes
powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1 -CheckOnly

# Optional: one-off after-hours test scan
powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1 -TestNow
```
An OS-level single-instance lock (`desktop/runtime/worker.lock`) prevents duplicate worker processes alongside the Neon `worker_heartbeat` lease. Closing the window (or pressing `Ctrl+C`) stops child processes and releases the DB lease gracefully.

---

## Local Development Setup

### Quick Start on Windows (SQLite, no Vercel/Neon/Docker needed)
```powershell
powershell -ExecutionPolicy Bypass -File d:\fvg_orb\orb-fvg-screener\start-screener.ps1
```
Optional flags:
- `-ScanIntervalSeconds 30` (default `60`, minimum `15`)
- `-BackendPort 8010` (auto-falls back from `8000` to `8010` if `8000` is busy)
- `-FrontendPort 3000`
- `-IgnoreMarketHours` (force continuous scans outside Mon–Fri `09:15–15:30` IST)
- `-DevMode` (use `next dev` instead of production `next start`)

### 1. Environment variables
```bash
cp .env.example .env
```
For local testing without PostgreSQL, `DATABASE_URL` defaults to SQLite (`sqlite+pysqlite:///./orb_fvg_screener.db`). For full PostgreSQL parity locally, use `docker-compose.yml`.

### 2. Backend & tests (Python 3.12+)
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt pytest httpx

cd backend
pytest -v
uvicorn main:app --reload --port 8000
```

### 3. Background worker
```bash
# In a second terminal from project root (set WORKER_IGNORE_MARKET_HOURS=true for after-hours smoke test)
python worker/worker.py
```

### 4. Frontend (Next.js)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`. Next.js proxies `/api/*` to `http://127.0.0.1:8000` automatically during local dev.

---

## Vercel Deployment Guide (Verified Configuration)

`vercel.json` uses Vercel's current **`services`** model (not the deprecated `experimentalServices`), explicit top-level **`rewrites`**, and **`daemons`** (beta) verified against official Vercel documentation:

- **`services.frontend`**: Next.js app in `frontend/`.
- **`services.backend`**: FastAPI ASGI app (`main:app`) in `backend/` (Python 3.12 default runtime, also pinned via `backend/.python-version` and `backend/pyproject.toml`).
- **`rewrites`**: Routes `/api/(.*)` to `backend` and `/(.*)` to `frontend`.
- **`daemons.scanner-worker` (Disabled on Hobby plan)**: Intentionally omitted from [vercel.json](vercel.json) so Hobby deployments do not run a 24/7 container and exceed the 420 GB-hr/month quota. Both [worker/worker.py](worker/worker.py) and root [Dockerfile.worker](Dockerfile.worker) remain intact so you can either:
  - Run `worker/worker.py` locally or on an external host pointed at Neon `ORB_FVG_SCREENER_DB_DATABASE_URL` / `DATABASE_URL`, **or**
  - Re-add the `daemons.scanner-worker` block (`root: "."`, `entrypoint: "Dockerfile.worker"`, `instances: { "bom1": 1 }`, `resources: { requests: { memory: "1Gi" } }`, `terminationGracePeriodSeconds: 60`) if you upgrade to Vercel Pro.
- **Neon PostgreSQL Integration**: Install **Neon Postgres** from the Vercel Marketplace. Backend [config.py](backend/app/config.py) reads `DATABASE_URL`, then Neon's prefixed `ORB_FVG_SCREENER_DB_DATABASE_URL` (and `_UNPOOLED`), then falls back to local SQLite. All `postgres://` / `postgresql://` URLs are normalized to `postgresql+psycopg://` with `sslmode=require` preserved and PgBouncer-safe `prepare_threshold=None` on `-pooler` hosts.

### Important Plan Limitations, Beta Features & Potential Charges

1. **Vercel Daemons is in Beta**:
   - Fixed regional instance counts only (no auto-scaling during beta).
   - Linux `amd64` container powered by `Dockerfile`.
   - **Hobby Plan Quota**: Allows 1–2 GiB memory (1 vCPU), **5 Active CPU-hours/month**, and **420 GB-hours/month of Provisioned Memory** across all team projects.
     - *Cost/Quota caveat:* Provisioned memory accrues continuously **even while idle** during off-market hours! A single `1024` MiB (1 GiB) daemon running 24/7 consumes **~720 GB-hours/month**, which **exceeds Hobby's 420 GB-hour free cap in ~17.5 days** and pauses the daemon until the next billing cycle.
   - **Pro Plan**: Supports 1–8 GiB instances and up to 16 vCPUs / 32 GiB concurrent memory across projects; usage charges apply.
   - *Mitigation option:* Scale down the daemon outside trading hours via `vercel daemons scale scanner-worker bom1=0` (and `bom1=1` pre-market), upgrade to Pro, or run the worker container on an external scheduler/VPS pointed at your Neon `DATABASE_URL`.
2. **Vercel Services**: New projects created on/after July 6, 2026 must use `services` + top-level `rewrites` (configured here); `experimentalServices` is rejected for new projects.
3. **Neon PostgreSQL**: Check Neon free-tier compute-hours/storage limits and autosuspend behavior when running a continuous worker that pings the database every 60s–300s (off-hours sleep is set to 300s by default to reduce wakeups).
4. **Deployment Checklist (Verify Independently Before Marking Live)**:
   - [ ] `GET /api/health` returns `database_ok: true`
   - [ ] `GET /api/market-status` returns `Asia/Kolkata` status
   - [ ] Neon tables exist (`stocks`, `candles`, `orb_levels`, `fvg_setups`, `scanner_states`, `confirmed_signals`, `worker_heartbeat`, `app_settings`)
   - [ ] `vercel daemons list` / `vercel daemons inspect scanner-worker` shows active container in `bom1` and `worker_heartbeat.last_heartbeat_at` advances
   - [ ] Frontend loads table, filters, sorting, and interactive `/stock/{symbol}` Lightweight Chart
   - [ ] `ADMIN_API_KEY` is configured as a Vercel secret env var
