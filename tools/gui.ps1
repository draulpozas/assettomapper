# Starts the local web GUI (draw the window, edit config.py, run the checks) and opens it in the browser.
#
# Usage (from anywhere):
#   powershell -ExecutionPolicy Bypass -File "<mapper folder>\tools\gui.ps1" [-Port 8765] [-NoBrowser]
#
# It uses the maps of the workspace (ASSETTOMAPPER_WORKSPACE, or "workspace" in settings.json, or this repository),
# like every other script. Ctrl+C stops it. See docs/gui.md.
param(
    [int]$Port = 8765,
    [switch]$NoBrowser
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {                 # worktree without its own .venv: the one of the repository's main copy
    try { $common = git -C $root rev-parse --path-format=absolute --git-common-dir 2>$null } catch { $common = $null }
    if ($common -and $LASTEXITCODE -eq 0) {
        $mainPy = Join-Path (Split-Path -Parent $common.Trim()) ".venv\Scripts\python.exe"
        if (Test-Path $mainPy) { $py = $mainPy }
    }
}
if (-not (Test-Path $py)) { Write-Host "Python environment not found ($py): see docs/install.md" -ForegroundColor Red; exit 1 }
$env:PYTHONIOENCODING = "utf-8"
$a = @("tools\gui\server.py", "--port", $Port)
if ($NoBrowser) { $a += "--no-browser" }
& $py @a
