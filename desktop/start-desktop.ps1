<#
.SYNOPSIS
  Launches the ORB + FVG Screener Windows Desktop Application.

.PARAMETER Mode
  neon-worker (default, requires Neon PostgreSQL — never silently falls back to SQLite)
  local       (optional offline SQLite full stack: FastAPI + worker + Next.js)

.PARAMETER Ui
  auto (default: pywebview -> tkinter + browser fallback), webview, tk, or browser.

.PARAMETER ScanIntervalSeconds
  Seconds between scans during NSE market hours (Mon-Fri 09:15-15:30 IST). Default: 60.

.PARAMETER TestNow
  Force scanning outside NSE market hours for one-off verification.

.PARAMETER CheckOnly
  Validate configuration and UI backend without starting worker processes.
#>
param(
  [ValidateSet("neon-worker", "local")]
  [string]$Mode = "neon-worker",

  [ValidateSet("auto", "webview", "tk", "browser")]
  [string]$Ui = "auto",

  [ValidateRange(15, 3600)]
  [int]$ScanIntervalSeconds = 60,

  [string]$InstanceId = "windows-laptop",

  [switch]$TestNow,

  [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
$Launcher = Join-Path $Root "desktop\launcher.py"

if (-not (Test-Path $VenvPython)) {
  throw "Virtualenv not found at $VenvPython. Run .\desktop\setup-windows.ps1 first."
}

$pyArgs = @(
  $Launcher,
  "--mode", $Mode,
  "--ui", $Ui,
  "--scan-interval", "$ScanIntervalSeconds",
  "--instance-id", $InstanceId
)
if ($TestNow) { $pyArgs += "--test-now" }
if ($CheckOnly) { $pyArgs += "--check-only" }

Set-Location $Root
& $VenvPython @pyArgs
exit $LASTEXITCODE
