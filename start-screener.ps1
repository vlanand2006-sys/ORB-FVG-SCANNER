<#
.SYNOPSIS
  Starts the entire ORB + FVG Retest Screener locally on Windows
  (FastAPI backend, Python background scanner worker, and Next.js frontend).
  Uses SQLite locally — no Vercel, Neon, or Docker required.

.PARAMETER ScanIntervalSeconds
  Seconds between scans during NSE market hours (Mon-Fri 09:15-15:30 IST). Default: 60.

.PARAMETER BackendPort
  Preferred FastAPI port (falls back to 8010 if 8000 is already occupied). Default: 8000.

.PARAMETER FrontendPort
  Next.js localhost port. Default: 3000.

.PARAMETER IgnoreMarketHours
  Force continuous scanning even outside NSE market hours (for testing).

.PARAMETER DevMode
  Run Next.js in dev mode (`npm run dev`) instead of production (`npm run start`).
#>
param(
  [ValidateRange(15, 3600)]
  [int]$ScanIntervalSeconds = 60,

  [int]$BackendPort = 8000,

  [int]$FrontendPort = 3000,

  [switch]$IgnoreMarketHours,

  [switch]$DevMode
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$WorkerScript = Join-Path $Root "worker\worker.py"
$FrontendDir = Join-Path $Root "frontend"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
$VenvUvicorn = Join-Path $Root ".venv\Scripts\uvicorn.exe"
$DbPath = (Join-Path $BackendDir "orb_fvg_screener.db") -replace "\\", "/"
$DatabaseUrl = "sqlite+pysqlite:///$DbPath"

if (-not (Test-Path $VenvPython)) {
  throw "Python virtualenv not found at $VenvPython. Create it and install backend/requirements.txt first."
}
if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
  throw "Frontend node_modules not found. Run 'npm install' inside $FrontendDir first."
}

function Test-PortInUse([int]$Port) {
  $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  return $null -ne $conn
}

if (Test-PortInUse $BackendPort) {
  $fallback = 8010
  if ($BackendPort -ne $fallback -and -not (Test-PortInUse $fallback)) {
    Write-Warning "Port $BackendPort is already in use. Falling back to backend port $fallback."
    $BackendPort = $fallback
  } else {
    throw "Backend port $BackendPort is already in use. Specify -BackendPort <free_port>."
  }
}

$IgnoreFlag = if ($IgnoreMarketHours) { "true" } else { "false" }

Write-Host "=== ORB + FVG Retest Screener (Local Windows Mode) ===" -ForegroundColor Cyan
Write-Host "Database       : $DatabaseUrl (SQLite WAL)"
Write-Host "Scan interval  : ${ScanIntervalSeconds}s (Mon-Fri 09:15-15:30 IST; ignore hours=$IgnoreFlag)"
Write-Host "Backend URL    : http://127.0.0.1:$BackendPort"
Write-Host "Frontend URL   : http://localhost:$FrontendPort"
Write-Host ""

# 1. Start FastAPI backend in a dedicated PowerShell window
$BackendCmd = @"
`$host.UI.RawUI.WindowTitle = 'ORB-FVG Backend (:$BackendPort)'
Set-Location '$BackendDir'
`$env:DATABASE_URL = '$DatabaseUrl'
`$env:WORKER_INTERVAL_SECONDS = '$ScanIntervalSeconds'
`$env:CORS_ORIGINS = 'http://localhost:$FrontendPort,http://127.0.0.1:$FrontendPort'
& '$VenvUvicorn' main:app --host 127.0.0.1 --port $BackendPort
"@
$backendProc = Start-Process powershell -ArgumentList "-NoExit", "-Command", $BackendCmd -PassThru

# 2. Start Python background scanner worker in a dedicated PowerShell window
$WorkerCmd = @"
`$host.UI.RawUI.WindowTitle = 'ORB-FVG Scanner Worker (${ScanIntervalSeconds}s)'
Set-Location '$BackendDir'
`$env:DATABASE_URL = '$DatabaseUrl'
`$env:WORKER_INTERVAL_SECONDS = '$ScanIntervalSeconds'
`$env:WORKER_OFF_HOURS_SLEEP_SECONDS = '300'
`$env:WORKER_IGNORE_MARKET_HOURS = '$IgnoreFlag'
& '$VenvPython' '$WorkerScript'
"@
$workerProc = Start-Process powershell -ArgumentList "-NoExit", "-Command", $WorkerCmd -PassThru

# 3. Wait for backend health check
Write-Host "Waiting for FastAPI backend health check..." -ForegroundColor Yellow
$healthy = $false
for ($i = 0; $i -lt 30; $i++) {
  try {
    $res = Invoke-RestMethod -Uri "http://127.0.0.1:$BackendPort/api/health" -TimeoutSec 2
    if ($res.database_ok -eq $true) {
      $healthy = $true
      break
    }
  } catch {
    Start-Sleep -Seconds 1
  }
}
if ($healthy) {
  Write-Host "Backend healthy and SQLite connected." -ForegroundColor Green
} else {
  Write-Warning "Backend did not answer /api/health within 30s — check the 'ORB-FVG Backend' window."
}

# 4. Build frontend if production build is missing (unless -DevMode)
$NextBuildId = Join-Path $FrontendDir ".next\BUILD_ID"
$FrontendScript = if ($DevMode) { "npx next dev -p $FrontendPort" } else { "npx next start -p $FrontendPort" }
if (-not $DevMode -and -not (Test-Path $NextBuildId)) {
  Write-Host "No production Next.js build found. Building frontend once..." -ForegroundColor Yellow
  Push-Location $FrontendDir
  try {
    $env:BACKEND_INTERNAL_URL = "http://127.0.0.1:$BackendPort"
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
  } finally {
    Pop-Location
  }
}

# 5. Start Next.js frontend in a dedicated PowerShell window
$FrontendCmd = @"
`$host.UI.RawUI.WindowTitle = 'ORB-FVG Frontend (:$FrontendPort)'
Set-Location '$FrontendDir'
`$env:BACKEND_INTERNAL_URL = 'http://127.0.0.1:$BackendPort'
$FrontendScript
"@
$frontendProc = Start-Process powershell -ArgumentList "-NoExit", "-Command", $FrontendCmd -PassThru

Write-Host ""
Write-Host "All 3 processes started!" -ForegroundColor Green
Write-Host "  Backend PID  : $($backendProc.Id)  -> http://127.0.0.1:$BackendPort/api/health"
Write-Host "  Worker PID   : $($workerProc.Id)"
Write-Host "  Frontend PID : $($frontendProc.Id)  -> http://localhost:$FrontendPort"
Write-Host ""
Write-Host "Open in your browser: http://localhost:$FrontendPort" -ForegroundColor Cyan
Write-Host "Close the 3 PowerShell windows (or press Ctrl+C in each) to stop cleanly."
