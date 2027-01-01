<#
.SYNOPSIS
  Starts ONLY the standalone Python background scanner worker (`worker/worker.py`)
  on Windows connected to Neon PostgreSQL (for use alongside Vercel Hobby web + API).

.PARAMETER ScanIntervalSeconds
  Seconds between scans during NSE market hours (Mon-Fri 09:15-15:30 IST). Default: 60.

.PARAMETER TestNow
  Sets WORKER_IGNORE_MARKET_HOURS=true for testing outside NSE market hours.

.PARAMETER InstanceId
  Optional worker instance label stored in worker_heartbeat. Default: windows-laptop.
#>
param(
  [ValidateRange(15, 3600)]
  [int]$ScanIntervalSeconds = 60,

  [switch]$TestNow,

  [string]$InstanceId = "windows-laptop"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorkerScript = Join-Path $Root "worker\worker.py"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
$EnvFile = Join-Path $Root ".env"
$EnvLocalFile = Join-Path $Root ".env.local"

if (-not (Test-Path $VenvPython)) {
  throw "Python virtualenv not found at $VenvPython. Create it and install backend/requirements.txt first."
}
if (-not (Test-Path $WorkerScript)) {
  throw "Worker script not found at $WorkerScript."
}

# Load KEY=VALUE entries from a dotenv file into process env without printing any values.
function Import-DotEnvSafe([string]$Path, [string[]]$AllowedKeys) {
  if (-not (Test-Path $Path)) { return }
  foreach ($line in Get-Content $Path) {
    $trimmed = $line.Trim()
    if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
    $eqIdx = $trimmed.IndexOf("=")
    if ($eqIdx -lt 1) { continue }
    $key = $trimmed.Substring(0, $eqIdx).Trim()
    if ($AllowedKeys -and ($AllowedKeys -notcontains $key)) { continue }
    # Never overwrite an already-set environment variable
    $existing = [Environment]::GetEnvironmentVariable($key, "Process")
    if (-not [string]::IsNullOrWhiteSpace($existing)) { continue }
    $val = $trimmed.Substring($eqIdx + 1).Trim()
    if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
      $val = $val.Substring(1, $val.Length - 2)
    }
    [Environment]::SetEnvironmentVariable($key, $val, "Process")
  }
}

$DbKeys = @(
  "DATABASE_URL",
  "DATABASE_URL_UNPOOLED",
  "ORB_FVG_SCREENER_DB_DATABASE_URL",
  "ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED",
  "DEFAULT_TIMEFRAME",
  "MIN_PRICE",
  "MAX_PRICE",
  "STALE_DATA_SECONDS",
  "WORKER_OFF_HOURS_SLEEP_SECONDS"
)

# Prefer .env; fall back to .env.local for DB URL keys only (never printing secret values).
Import-DotEnvSafe -Path $EnvFile -AllowedKeys $DbKeys
Import-DotEnvSafe -Path $EnvLocalFile -AllowedKeys @(
  "DATABASE_URL",
  "DATABASE_URL_UNPOOLED",
  "ORB_FVG_SCREENER_DB_DATABASE_URL",
  "ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED"
)

# Enforce PostgreSQL (never silently fall back to local SQLite)
$env:WORKER_REQUIRE_POSTGRES = "true"
$env:WORKER_INTERVAL_SECONDS = "$ScanIntervalSeconds"
$env:WORKER_INSTANCE_ID = $InstanceId
$env:WORKER_IGNORE_MARKET_HOURS = if ($TestNow) { "true" } else { "false" }

Write-Host "=== ORB-FVG Standalone Neon Worker ===" -ForegroundColor Cyan
Write-Host "Python        : $VenvPython"
Write-Host "Worker        : $WorkerScript"
Write-Host "Require PG    : true (no SQLite fallback)"
Write-Host "Instance ID   : $InstanceId"
Write-Host "Scan Interval : ${ScanIntervalSeconds}s"
Write-Host "TestNow Mode  : $([bool]$TestNow)"
Write-Host "Press Ctrl+C to stop gracefully and release the DB lease."
Write-Host ""

Set-Location $Root
& $VenvPython $WorkerScript
exit $LASTEXITCODE
