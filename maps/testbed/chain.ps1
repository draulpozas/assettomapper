# Whole chain of the test bench map (from the root of the copy):
#   powershell -File maps\testbed\chain.ps1 [first step: synth|network|terrain|trees|vines|build]
param([string]$from = "synth")
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot\..\.."
Set-Location $root
(Get-Process -Id $PID).PriorityClass = "BelowNormal"
$py = "$root\.venv\Scripts\python.exe"
$steps = @(
    @("synth",   "tools\synth_map.py"),
    @("network", "tools\network.py"),
    @("terrain", "tools\terrain_tex.py"),
    @("trees",   "tools\trees.py"),
    @("vines",   "tools\vineyards.py"),
    @("build",   "tools\build_track.py", "--install")
)
$on = $false
foreach ($s in $steps) {
    if ($s[0] -eq $from) { $on = $true }
    if (-not $on) { continue }
    Write-Output "=== $($s[0]) $(Get-Date -Format HH:mm:ss)"
    $args_ = @($s[1]) + $s[2..($s.Length)] + @("--map", "testbed") | Where-Object { $_ }
    & $py @args_
    if ($LASTEXITCODE -ne 0) { Write-Output "FAILED in $($s[0])"; exit 1 }
}
Write-Output "=== end $(Get-Date -Format HH:mm:ss)"
