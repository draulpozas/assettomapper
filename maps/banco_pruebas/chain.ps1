# Cadena completa del banco de pruebas (desde la raíz de la worktree):
#   powershell -File maps\banco_pruebas\chain.ps1 [paso inicial: synth|network|terrain|trees|build]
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
    @("build",   "tools\build_track.py", "--install")
)
$on = $false
foreach ($s in $steps) {
    if ($s[0] -eq $from) { $on = $true }
    if (-not $on) { continue }
    Write-Output "=== $($s[0]) $(Get-Date -Format HH:mm:ss)"
    $args_ = @($s[1]) + $s[2..($s.Length)] + @("--map", "banco_pruebas") | Where-Object { $_ }
    & $py @args_
    if ($LASTEXITCODE -ne 0) { Write-Output "FALLO en $($s[0])"; exit 1 }
}
Write-Output "=== fin $(Get-Date -Format HH:mm:ss)"
