# Rebuilds a map with the current code and installs it in AC.
#
# Usage (from anywhere):
#   powershell -ExecutionPolicy Bypass -File "<mapper folder>\tools\rebuild.ps1" <map> [options]
#
#   <map>           map id (folder in maps/), e.g. banco_pruebas
#   -From <step>    start at another step: network, widths, terrain, trees, vines, build, refmap
#                   (default trees, or terrain if the config has TREE_SHADOW; refmap = only the reference map)
#   -Full           whole chain from network (network changes: TRANSITION_AUTO, INCLUDE, SEGMENT...)
#   -NoInstall      build without copying to AC
#   -DryRun         only say what it would do (branch check and steps), without running anything
#   -Force          go on even if there are branches with changes to this map that this copy does not have
#   -Registry       without a map: only rewrite BUILDS.txt (root of the main copy) and exit
#                   (-Registro, the old name, still works for one version)
#
# After the build it makes the reference map (maps/<map>/out/reference_map.png): relief, roads and villages.
# If that step fails it only warns: the build is already done.
#
# At the end (successful or not) it rewrites BUILDS.txt: which master version the last build of each map used.
#
# Runs at BelowNormal priority, stops at the first failure and leaves the log in maps/<map>/rebuild_<date>.log.
# After a failure, go on from that step with -From <step>.
param(
    [Parameter(Position = 0)][string]$Map = "",
    [ValidateSet("network", "widths", "terrain", "trees", "vines", "build", "refmap")][string]$From = "",
    [switch]$Full,
    [switch]$NoInstall,
    [switch]$DryRun,
    [switch]$Force,
    [Alias("Registro")][switch]$Registry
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
$env:PYTHONIOENCODING = "utf-8"
function Update-Registry { & $py (Join-Path $root "tools\build_registry.py") 2>&1 | ForEach-Object { Write-Host "$_" } }
if ($Registry) { Update-Registry; exit 0 }
if (-not $Map) { Write-Host "Missing the map: rebuild.ps1 <map>  (or -Registry)" -ForegroundColor Red; exit 1 }
$mapDir = Join-Path $root "maps\$Map"
if (-not (Test-Path (Join-Path $mapDir "config.py"))) { Write-Host "maps\$Map\config.py does not exist" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $py)) { Write-Host "Python environment not found ($py)" -ForegroundColor Red; exit 1 }
if (-not (Test-Path (Join-Path $mapDir "data"))) {
    Write-Host "maps\$Map has no downloaded data (data\) in this copy: $root" -ForegroundColor Red; exit 1
}

# --- 1. branches with changes to this map (config, network, widths...) that this copy does not have
$branch = (git rev-parse --abbrev-ref HEAD).Trim()
$pending = @()
foreach ($b in (git for-each-ref --format="%(refname:short)" refs/heads)) {
    $b = $b.Trim()
    if ($b -eq $branch) { continue }
    git diff --quiet "HEAD...$b" -- "maps/$Map"           # what the branch changes in the map since it forked
    if ($LASTEXITCODE -eq 0) { continue }
    $n = [int](git rev-list --count --no-merges "HEAD..$b" -- "maps/$Map")
    $files = (git diff --name-only "HEAD...$b" -- "maps/$Map" | ForEach-Object { $_ -replace "^maps/$Map/", "" }) -join ", "
    $pending += "  $b : $n commit(s); changes $files"
}
Write-Host "Copy: $root  (branch $branch, $((git log -1 --format='%h %cs') ))"
if ($pending.Count -gt 0) {
    Write-Host "There are branches with changes to this map that this copy does not have:" -ForegroundColor Yellow
    $pending | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
    if (-not $Force) {
        Write-Host "If you build now, the map comes out without those changes. Merge them first, or repeat with -Force." -ForegroundColor Yellow
        if (-not $DryRun) { exit 1 }
    }
}

# --- 2. which steps to run, from the map's config
$env:ASSETTOMAPPER_MAP = $Map
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$probe = "import sys; sys.argv=['x']; sys.path.insert(0, 'tools'); import mapcfg as M; " +
         "g=lambda k: getattr(M.C, k, None) is not None; print(int(g('TREE_SHADOW')), int(g('VINEYARDS')))"
$flags = (& $py -c $probe).Trim().Split(" ")
if ($LASTEXITCODE -ne 0) { Write-Host "Could not read the config of $Map" -ForegroundColor Red; exit 1 }
$shadow = $flags[0] -eq "1"; $vines = $flags[1] -eq "1"

$build = @("tools\build_track.py"); if (-not $NoInstall) { $build += "--install" }
$steps = @(
    @{ id = "network"; args = @("tools\network.py") },
    @{ id = "widths";  args = @("tools\road_widths.py") },
    @{ id = "terrain"; args = @("tools\terrain_tex.py") },
    @{ id = "trees";   args = @("tools\trees.py") },
    @{ id = "vines";   args = @("tools\vineyards.py"); skip = (-not $vines) },
    @{ id = "build";   args = $build },
    @{ id = "refmap";  args = @("tools\reference_map.py"); soft = $true }   # reference map (out/reference_map.png)
)
if (-not $From) { $From = if ($Full) { "network" } elseif ($shadow) { "terrain" } else { "trees" } }
# without a network change the vineyards do not change: they are only redone in the whole chain or when asked to start before trees
$run = @(); $on = $false
foreach ($s in $steps) {
    if ($s.id -eq $From) { $on = $true }
    if (-not $on -or $s.skip) { continue }
    if ($s.id -eq "vines" -and @("network", "widths", "terrain") -notcontains $From) { continue }
    $run += $s
}
Write-Host ("Steps: " + (($run | ForEach-Object { $_.id }) -join " -> ") + $(if (-not ($run | Where-Object { $_.id -eq 'build' })) { "" } elseif ($NoInstall) { "  (not installed)" } else { "  + install in AC" }))
if ($DryRun) { Write-Host "(dry run: nothing is executed)"; exit 0 }

# --- 3. run
(Get-Process -Id $PID).PriorityClass = "BelowNormal"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$log = Join-Path $mapDir ("rebuild_" + (Get-Date -Format "yyyyMMdd_HHmm") + ".log")
$w = New-Object System.IO.StreamWriter($log, $false, (New-Object System.Text.UTF8Encoding($false)))
$w.AutoFlush = $true
function Out-Log($text, $color = "") {
    if ($color) { Write-Host $text -ForegroundColor $color } else { Write-Host $text }
    $w.WriteLine($text)
}
$commit = (git rev-parse HEAD).Trim()
$dirty = if (git status --porcelain -- tools "maps/$Map") { " +uncommitted changes" } else { "" }
# tools/build_registry.py reads this header and the "=== end:" / "FAILED in" lines: keep their format in step with it
Out-Log "=== $Map from $From, $(Get-Date -Format 'yyyy-MM-dd HH:mm')  ($root, branch $branch, commit $commit$dirty)"
$t0 = Get-Date
$ErrorActionPreference = "Continue"     # python writes warnings to stderr: they must not stop the chain
foreach ($s in $run) {
    $ts = Get-Date
    Out-Log "=== $($s.id)  $(Get-Date -Format HH:mm:ss)" "Cyan"
    $a = $s.args + @("--map", $Map)
    & $py @a 2>&1 | ForEach-Object { Out-Log "$_" }
    $code = $LASTEXITCODE
    $min = [math]::Round(((Get-Date) - $ts).TotalMinutes, 1)
    if ($code -ne 0 -and $s.soft) {
        Out-Log "WARNING: $($s.id) failed (exit code $code); the build is fine. To repeat it: -From $($s.id)" "Yellow"
        continue
    }
    if ($code -ne 0) {
        Out-Log "FAILED in $($s.id) (exit code $code, $min min). To go on from here: -From $($s.id)" "Red"
        Out-Log "Log: $log"
        $w.Close(); Update-Registry; exit 1
    }
    Out-Log "--- $($s.id) OK ($min min)" "Green"
}
$tot = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
Out-Log "=== end: $Map rebuilt in $tot min$(if (-not $NoInstall -and ($run | Where-Object { $_.id -eq 'build' })) { ' and installed in AC' })" "Green"
Out-Log "Log: $log"
$w.Close()
Update-Registry
