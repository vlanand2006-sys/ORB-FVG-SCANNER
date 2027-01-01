<#
.SYNOPSIS
  One-time Windows setup script for a fresh clone of ORB-FVG-SCANNER.

.PARAMETER SkipDesktopPip
  Skip installing optional pywebview (the app will automatically use tkinter + default browser fallback).

.PARAMETER SkipFrontendBuild
  Skip running `npm run build` in frontend/.

.PARAMETER SkipShortcut
  Skip automatically creating the "ORB-FVG Scanner" Windows Desktop shortcut.
#>
param(
  [switch]$SkipDesktopPip,
  [switch]$SkipFrontendBuild,
  [switch]$SkipShortcut
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvDir = Join-Path $Root ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$BackendReqs = Join-Path $Root "backend\requirements.txt"
$DesktopReqs = Join-Path $Root "desktop\requirements-desktop.txt"
$FrontendDir = Join-Path $Root "frontend"
$EnvExample = Join-Path $Root ".env.example"
$EnvFile = Join-Path $Root ".env"

Write-Host "=== ORB + FVG Screener Windows Desktop Setup ===" -ForegroundColor Cyan

# 1. Verify Python & Node runtimes
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { throw "Python 3.12+ is required. Install from https://www.python.org/downloads/." }
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) { throw "Node.js 20+ is required for the local Next.js dashboard. Install from https://nodejs.org/." }

Write-Host "Python : $(& python --version)"
Write-Host "Node   : $(& node --version)"

# 2. Create virtualenv if missing
if (-not (Test-Path $VenvPython)) {
  Write-Host "Creating Python virtual environment at $VenvDir..." -ForegroundColor Yellow
  python -m venv $VenvDir
}

# 3. Install backend dependencies (+ optional pytest/httpx & pywebview)
Write-Host "Installing backend Python dependencies..." -ForegroundColor Yellow
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r $BackendReqs pytest httpx

if (-not $SkipDesktopPip -and (Test-Path $DesktopReqs)) {
  Write-Host "Installing optional native desktop shell (pywebview)..." -ForegroundColor Yellow
  & $VenvPython -m pip install -r $DesktopReqs
  if ($LASTEXITCODE -ne 0) {
    Write-Warning "pywebview installation failed; desktop app will use built-in tkinter + browser fallback."
  }
}

# 4. Install frontend dependencies
if (Test-Path (Join-Path $FrontendDir "package-lock.json")) {
  Write-Host "Installing frontend dependencies (npm ci)..." -ForegroundColor Yellow
  Push-Location $FrontendDir
  try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed." }
    if (-not $SkipFrontendBuild) {
      Write-Host "Building Next.js frontend..." -ForegroundColor Yellow
      npm run build
      if ($LASTEXITCODE -ne 0) { throw "Frontend production build failed." }
    }
  } finally {
    Pop-Location
  }
}

# 5. Create safe .env from .env.example if missing
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
  Copy-Item $EnvExample $EnvFile
  Write-Host "Created .env from .env.example (placeholders only)." -ForegroundColor Green
} else {
  Write-Host ".env already exists — preserved unchanged." -ForegroundColor Green
}

# 6. Create Windows Desktop shortcut "ORB-FVG Scanner" automatically (unless skipped)
$ShortcutScript = Join-Path $Root "desktop\create-shortcut.ps1"
if (-not $SkipShortcut -and (Test-Path $ShortcutScript)) {
  Write-Host "Creating desktop shortcut 'ORB-FVG Scanner'..." -ForegroundColor Yellow
  & powershell -NoProfile -ExecutionPolicy Bypass -File $ShortcutScript
}

Write-Host ""
Write-Host "Setup complete!" -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "  1. For default neon-worker mode: add your Neon pooled URL to .env as ORB_FVG_SCREENER_DB_DATABASE_URL"
Write-Host "  2. Double-click the 'ORB-FVG Scanner' icon on your Desktop, OR run:"
Write-Host "       powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1"
Write-Host "  3. Or run local SQLite mode (no Neon required):"
Write-Host "       powershell -ExecutionPolicy Bypass -File .\desktop\start-desktop.ps1 -Mode local"
