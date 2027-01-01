<#
.SYNOPSIS
  Creates (or removes) the Windows Desktop shortcut "ORB-FVG Scanner.lnk".

.DESCRIPTION
  Launches desktop\start-desktop.ps1 with the default neon-worker configuration
  in a hidden PowerShell window so double-clicking the icon opens the native
  ORB-FVG Scanner desktop window directly without keeping a console open.
  Stores NO credentials inside the shortcut or script.

.PARAMETER ShortcutName
  Display name of the desktop shortcut (without .lnk). Default: "ORB-FVG Scanner".

.PARAMETER Remove
  Delete the existing desktop shortcut instead of creating/updating it.
#>
param(
  [string]$ShortcutName = "ORB-FVG Scanner",
  [switch]$Remove
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$StartScript = Join-Path $Root "desktop\start-desktop.ps1"
$IconPath = Join-Path $Root "desktop\assets\orb-fvg-scanner.ico"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "$ShortcutName.lnk"

if ($Remove) {
  if (Test-Path $ShortcutPath) {
    Remove-Item $ShortcutPath -Force
    Write-Host "Removed desktop shortcut: $ShortcutPath" -ForegroundColor Yellow
  } else {
    Write-Host "Desktop shortcut not found: $ShortcutPath"
  }
  exit 0
}

if (-not (Test-Path $StartScript)) {
  throw "Launcher script not found: $StartScript"
}
if (-not (Test-Path $IconPath)) {
  throw "Application icon not found: $IconPath"
}
if (-not (Test-Path $DesktopDir)) {
  throw "Windows Desktop folder not found: $DesktopDir"
}

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
# Launches default neon-worker mode silently (no manual PowerShell required)
$Shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$StartScript`""
$Shortcut.WorkingDirectory = $Root
$Shortcut.IconLocation = "$IconPath,0"
$Shortcut.Description = "ORB-FVG Scanner — NSE ORB + FVG Retest & Momentum Expansion Desktop App (Neon Worker)"
# 7 = Minimized (prevents brief console flash when double-clicked)
$Shortcut.WindowStyle = 7
$Shortcut.Save()

Write-Host "Created desktop shortcut successfully!" -ForegroundColor Green
Write-Host "  Path       : $ShortcutPath"
Write-Host "  Target     : $($Shortcut.TargetPath)"
Write-Host "  Arguments  : $($Shortcut.Arguments)"
Write-Host "  WorkDir    : $($Shortcut.WorkingDirectory)"
Write-Host "  Icon       : $($Shortcut.IconLocation)"
