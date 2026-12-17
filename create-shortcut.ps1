<#
.SYNOPSIS
    Creates Windows Desktop and Start Menu shortcuts for Morph with the Morph icon.
.DESCRIPTION
    Launches Morph silently via pythonw.exe in standalone desktop app mode (titled "Morph"
    with no browser address bar and no console window).
#>

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $projectRoot ".venv\Scripts\pythonw.exe"
$launcher = Join-Path $projectRoot "morph_app.pyw"
$iconPath = Join-Path $projectRoot "morph\static\img\morph.ico"

if (-not (Test-Path $pythonw)) {
    Write-Error "Virtual environment pythonw.exe not found at $pythonw. Create .venv first."
    exit 1
}

$wsh = New-Object -ComObject WScript.Shell

$desktopDir = [Environment]::GetFolderPath("Desktop")
if (-not $desktopDir) { $desktopDir = Join-Path $env:USERPROFILE "Desktop" }
$startMenuBase = [Environment]::GetFolderPath("StartMenu")
if (-not $startMenuBase) { $startMenuBase = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu" }
$startMenuDir = Join-Path $startMenuBase "Programs"

$targets = @(
    (Join-Path $desktopDir "Morph.lnk"),
    (Join-Path $startMenuDir "Morph.lnk")
)

foreach ($lnkPath in $targets) {
    $shortcut = $wsh.CreateShortcut($lnkPath)
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = "`"$launcher`""
    $shortcut.WorkingDirectory = $projectRoot
    $shortcut.Description = "Morph - Local-first file toolkit"
    if (Test-Path $iconPath) {
        $shortcut.IconLocation = "$iconPath,0"
    }
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    Write-Host "Created shortcut: $lnkPath" -ForegroundColor Green
}

Write-Host "`nDone! You can now launch Morph from your Desktop or press Win and type 'Morph'." -ForegroundColor Cyan
