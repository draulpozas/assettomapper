# Rebuilds a map with the current code and installs it in AC.
#
# Usage (from anywhere):
#   powershell -ExecutionPolicy Bypass -File "<mapper folder>\tools\rebuild.ps1" <map> [options]
#
#   <map>           map id (folder in <workspace>\maps\), e.g. testbed. The workspace is
#                   ASSETTOMAPPER_WORKSPACE, or "workspace" in settings.json, or this repository (tools\workspace.py)
#   -From <step>    start at another step: osm, dem, network, horizon, ortho, widths, profiles, terrain, extras, trees, vines,
#                   build, layouts, refmap (default trees, or terrain if the config has TREE_SHADOW; refmap = only the
#                   reference map).
#                   -From layouts updates only the starts, the AI line and the traffic of a map that is already built
#                   (about 2 minutes); the other chains do not run that step, because build does it too.
#                   -From osm is the whole chain of a new map: downloads (OSM, elevation, horizon ring, orthophoto,
#                   cadastre) -> network -> widths -> profiles -> textures -> trees -> build -> reference map. horizon, the
#                   cadastre and vines only run if the config uses them. The orthophoto and cadastre downloads only
#                   run when starting at osm, dem, horizon, ortho or buildings (the orthophoto also at network,
#                   in a corridor that is cut: CORRIDOR with HORIZON).
#                   The optional OSM data (data\osm\power.json for POWER_LINES, data\osm\barriers.json for BARRIERS) are
#                   downloaded before trees in any chain that places trees or builds, when a file is missing; with power
#                   lines to get, a chain that started after trees then places them again.
#                   A download that fails only warns: the map is built without them.
#   -Full           the whole chain, with the downloads that are missing: the same as -From osm, except that the
#                   elevation is not downloaded again if it is on disk for the same window (first build, or network
#                   changes: TRANSITION_AUTO, INCLUDE, SEGMENT...). It needs internet when something is missing, and
#                   a download that fails stops the chain. A map with invented data (tools\synth_map.py) starts at
#                   network, without downloads. With -From, -From says where the chain starts.
#   -NoInstall      build without copying to AC
#   -DryRun         only say what it would do (branch check and steps), without running anything; a line
#                   "Cannot build: ..." says that the chain would stop before starting
# A chain that builds does not start if the config has no starts, or has AI_LINE on without LOOP.
#   -Force          go on even if there are branches with changes to this map that this copy does not have
#   -Registry       without a map: only rewrite BUILDS.txt (root of the workspace) and exit
#                   (-Registro, the old name, still works for one version)
#   -Lock           without a map: write <workspace>\mapper.lock with the mapper's current commit and exit
#
# mapper.lock (optional, in the root of the workspace when the maps are apart): the mapper commit the maps expect.
# If the mapper is at another commit, rebuild.ps1 warns (on screen and in the log) but does not stop.
#
# After the build it makes the reference map (maps/<map>/out/reference_map.png): relief, roads and villages.
# If that step fails it only warns: the build is already done.
#
# At the end (successful or not) it rewrites BUILDS.txt: which mapper version (and maps commit, when the maps are
# in a repository of their own) the last build of each map used.
#
# Git is optional. With the mapper from a zip download, or maps in a folder without git, the build is the same: what
# needs git (versions in the log, BUILDS.txt, mapper.lock, the check of other branches) is left out, and the log says so.
#
# Runs at BelowNormal priority, stops at the first failure and leaves the log in maps/<map>/rebuild_<date>.log.
# After a failure, go on from that step with -From <step> (the log says which; -Full if network failed in a chain
# that had still to download the photo).
param(
    [Parameter(Position = 0)][string]$Map = "",
    [ValidateSet("osm", "dem", "network", "horizon", "ortho", "buildings", "widths", "profiles", "terrain", "extras", "trees", "vines", "build", "layouts", "refmap")][string]$From = "",
    [switch]$Full,
    [switch]$NoInstall,
    [switch]$DryRun,
    [switch]$Force,
    [Alias("Registro")][switch]$Registry,
    [switch]$Lock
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
# output of git in $dir, or $null if git is missing or fails there; its errors never stop the script
$hasGit = [bool](Get-Command git -ErrorAction SilentlyContinue)
function Get-Git([string]$dir, [string[]]$gitArgs) {
    if (-not $hasGit) { return $null }
    $ErrorActionPreference = "Continue"
    $out = & git -C $dir @gitArgs 2>$null
    if ($LASTEXITCODE -eq 0) { $out }
}
# the mapper's folder must be the top of its repository: a zip unpacked inside someone else's repository is not one
$mapperGit = [bool](Get-Git $root @("rev-parse", "--verify", "--quiet", "HEAD")) -and -not (Get-Git $root @("rev-parse", "--show-prefix"))
function Update-Registry { & $py (Join-Path $root "tools\build_registry.py") 2>&1 | ForEach-Object { Write-Host "$_" } }
if ($Registry) { Update-Registry; exit 0 }
if (-not (Test-Path $py)) { Write-Host "Python environment not found ($py)" -ForegroundColor Red; exit 1 }
if ($Lock) {
    if (-not $mapperGit) { Write-Host "mapper.lock needs the mapper to be a git repository (git clone, not a zip download)" -ForegroundColor Red; exit 1 }
    $ws = @(& $py (Join-Path $root "tools\workspace.py"))[0].Trim()
    if ($ws -eq $root) { Write-Host "No workspace apart from the mapper: mapper.lock is not needed" -ForegroundColor Yellow; exit 1 }
    $c = (git rev-parse HEAD).Trim()
    if (git status --porcelain -- tools) { Write-Host "Note: the mapper has uncommitted changes in tools/; the lock is its last commit" -ForegroundColor Yellow }
    $text = "# Mapper commit these maps expect (tools\rebuild.ps1 -Lock writes it; rebuild.ps1 warns if the mapper is elsewhere)`n" +
            "# $((git log -1 --format='%cs %s' $c))  [$((git describe --tags --always $c).Trim())]`n$c`n"
    [System.IO.File]::WriteAllText((Join-Path $ws "mapper.lock"), $text, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "mapper.lock: $ws\mapper.lock = $c"
    exit 0
}
if (-not $Map) { Write-Host "Missing the map: rebuild.ps1 <map>  (or -Registry, -Lock)" -ForegroundColor Red; exit 1 }
$where = @(& $py (Join-Path $root "tools\workspace.py") $Map)
if ($LASTEXITCODE -ne 0 -or $where.Count -lt 2) { Write-Host "Could not resolve the workspace (tools\workspace.py)" -ForegroundColor Red; exit 1 }
$workspace = $where[0].Trim(); $mapDir = $where[1].Trim()
if (-not (Test-Path (Join-Path $mapDir "config.py"))) { Write-Host "$mapDir\config.py does not exist" -ForegroundColor Red; exit 1 }
if (-not (Test-Path (Join-Path $mapDir "data"))) {
    Write-Host "$mapDir has no downloaded data (data\)" -ForegroundColor Red; exit 1
}

# git repository that holds the map (the mapper's, or the maps' own one) and the map's path inside it
$mapsTop = $null; $mapRel = "maps/$Map"
if (Get-Git $mapDir @("rev-parse", "--verify", "--quiet", "HEAD")) {      # in a repository with at least one commit
    $mapsTop = (Resolve-Path (Get-Git $mapDir @("rev-parse", "--show-toplevel")).Trim()).Path
    $mapRel = ([string](Get-Git $mapDir @("rev-parse", "--show-prefix"))).Trim().TrimEnd("/")
}
$sameRepo = $mapsTop -and ($mapsTop -eq $root)

# --- 1. branches with changes to this map (config, network, widths...) that this copy does not have
$pending = @()
if ($mapsTop) {
    $mbranch = (git -C $mapsTop rev-parse --abbrev-ref HEAD).Trim()
    foreach ($b in (git -C $mapsTop for-each-ref --format="%(refname:short)" refs/heads)) {
        $b = $b.Trim()
        if ($b -eq $mbranch) { continue }
        git -C $mapsTop diff --quiet "HEAD...$b" -- "$mapRel"     # what the branch changes in the map since it forked
        if ($LASTEXITCODE -eq 0) { continue }
        $n = [int](git -C $mapsTop rev-list --count --no-merges "HEAD..$b" -- "$mapRel")
        $files = (git -C $mapsTop diff --name-only "HEAD...$b" -- "$mapRel" | ForEach-Object { $_ -replace "^$mapRel/", "" }) -join ", "
        $pending += "  $b : $n commit(s); changes $files"
    }
}
if ($mapperGit) {
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    Write-Host "Mapper: $root  (branch $branch, $((git log -1 --format='%h %cs') ), version $((git describe --tags --always).Trim()))"
} else {
    $branch = "-"
    Write-Host "Mapper: $root"
}
if (-not $sameRepo) {
    $mapsInfo = if ($mapsTop) { "branch $mbranch, $((git -C $mapsTop log -1 --format='%h %cs'))" } else { "not in git" }
    Write-Host "Maps:   $workspace  ($mapsInfo)"
}
# mapper.lock: the mapper commit the maps expect; another one only gives a warning
$lockNote = ""
$lockFile = Join-Path $workspace "mapper.lock"
if (-not $sameRepo -and (Test-Path $lockFile) -and -not $mapperGit) {
    $lockNote = "WARNING: mapper.lock cannot be checked: the mapper is not a git repository"
    Write-Host $lockNote -ForegroundColor Yellow
} elseif (-not $sameRepo -and (Test-Path $lockFile)) {
    $want = (Get-Content $lockFile | Where-Object { $_ -match "^\s*[0-9a-f]{7,40}\s*$" } | Select-Object -First 1)
    $head = (git rev-parse HEAD).Trim()
    if (-not $want) {
        $lockNote = "WARNING: mapper.lock has no commit; write it with rebuild.ps1 -Lock"
    } else {
        $want = $want.Trim()
        $lockAt = (git rev-parse --verify --quiet "$want^{commit}" 2>$null)
        if (-not $lockAt) {
            $lockNote = "WARNING: mapper.lock expects mapper commit $want, which this mapper copy does not have (git fetch?); it is at $($head.Substring(0, 7))"
        } elseif ($lockAt.Trim() -ne $head) {
            $lockAt = $lockAt.Trim()
            $ahead = [int](git rev-list --count "$lockAt..HEAD"); $back = [int](git rev-list --count "HEAD..$lockAt")
            $lockNote = "WARNING: mapper.lock expects mapper $((git describe --tags --always $lockAt).Trim()) ($((git log -1 --format='%cs' $lockAt))); " +
                        "the mapper is at $((git describe --tags --always HEAD).Trim()) ($ahead commit(s) newer, $back older). " +
                        "Building anyway; to accept this version: rebuild.ps1 -Lock"
        }
    }
    if ($lockNote) { Write-Host $lockNote -ForegroundColor Yellow } else { Write-Host "mapper.lock: the mapper is at the expected commit" }
}
# what is left out without git (on screen, and in the log after its header)
$gitNotes = @()
$why = if ($hasGit) { "is not in a git repository" } else { "cannot be read: git is not installed" }
if (-not $mapperGit) { $gitNotes += "note: the mapper $why; no mapper version in this log and no BUILDS.txt" }
if (-not $mapsTop) { $gitNotes += "note: the map folder $why; no maps commit and no check of other branches" }
$gitNotes | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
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
$env:ASSETTOMAPPER_WORKSPACE = $workspace          # the same workspace for every step, whatever settings.json says later
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$probe = "import sys; sys.argv=['x']; sys.path.insert(0, 'tools'); import mapcfg as M; " +
         "import crops, barriers, corridor; o=barriers.options(M.C); g=lambda k: getattr(M.C, k, None) is not None; print(int(g('TREE_SHADOW')), int(getattr(M.C, 'VINEYARDS', None) not in (None, False)), int(g('HORIZON')), int(getattr(M.C, 'BUILDINGS_SOURCE', None) == 'catastro'), int(crops.active(M.C)), int(M.data_invented()), int(M.dem_current()), int(getattr(M.C, 'POWER_LINES', True) not in (None, False)), int(bool(o and o['osm'])), int(corridor.CUT is not None))"
$flags = (& $py -c $probe).Trim().Split(" ")
if ($LASTEXITCODE -ne 0) { Write-Host "Could not read the config of $Map" -ForegroundColor Red; exit 1 }
$shadow = $flags[0] -eq "1"; $vines = $flags[1] -eq "1"; $horizon = $flags[2] -eq "1"; $catastro = $flags[3] -eq "1"; $crops = $flags[4] -eq "1"; $invented = $flags[5] -eq "1"; $demCurrent = $flags[6] -eq "1"; $power = $flags[7] -eq "1"; $fences = $flags[8] -eq "1"; $cut = $flags[9] -eq "1"
# -Full without -From goes through the downloads, which keep what is on disk; fetch_dem.py does not, so it is skipped here
$keepDem = $Full -and -not $From -and $demCurrent

$build = @("tools\build_track.py"); if (-not $NoInstall) { $build += "--install" }
$layouts = @("tools\relayout.py"); if (-not $NoInstall) { $layouts += "--install" }
$steps = @(
    @{ id = "osm";     args = @("tools\fetch_osm.py") },
    @{ id = "dem";     args = @("tools\fetch_dem.py"); skip = $keepDem },
    @{ id = "network"; args = @("tools\network.py") },
    @{ id = "horizon"; args = @("tools\horizon.py"); skip = (-not $horizon -or $invented) },      # after the network: a corridor is cut around it
    @{ id = "ortho";   args = @("tools\fetch_ortho.py") },
    @{ id = "buildings"; args = @("tools\fetch_buildings.py"); skip = (-not $catastro) },
    @{ id = "widths";  args = @("tools\road_widths.py") },
    @{ id = "profiles"; args = @("tools\build_track.py", "--profiles") },     # a step in the road stops the chain here
    @{ id = "terrain"; args = @("tools\terrain_tex.py") },
    @{ id = "extras";  args = @("tools\fetch_osm.py", "--extras"); skip = (-not ($power -or $fences)); soft = $true },
    @{ id = "trees";   args = @("tools\trees.py") },
    @{ id = "vines";   args = @("tools\vineyards.py"); skip = (-not $vines) },
    @{ id = "build";   args = $build },
    @{ id = "layouts"; args = $layouts; skip = ($From -ne "layouts") },   # build already writes the starts
    @{ id = "refmap";  args = @("tools\reference_map.py"); soft = $true }   # reference map (out/reference_map.png)
)
# invented data (test maps): -Full starts at network, or the downloads would put real photo blocks over the invented ones
if (-not $From) { $From = if ($Full) { if ($invented) { "network" } else { "osm" } } elseif ($shadow) { "terrain" } else { "trees" } }
# without a network change the vineyards do not change: they are only redone in the whole chain or when asked to start before trees
# (with CROPS, also from trees: the crops decide where there are no vines)
$run = @(); $on = $false
foreach ($s in $steps) {
    if ($s.id -eq $From) { $on = $true }
    if (-not $on -or $s.skip) { continue }
    # the extras step of a chain is only there to download what is missing (see below); -From extras always runs it
    if ($s.id -eq "extras" -and $From -ne "extras") { continue }
    # the orthophoto and cadastre downloads are only part of the chain that starts at the downloads (they take long)
    # (a cut corridor only has the photo around its roads: with another network, the blocks it lacks are downloaded)
    $newRoads = $cut -and -not $invented -and $From -eq "network" -and $s.id -eq "ortho"
    if (@("ortho", "buildings") -contains $s.id -and -not $newRoads -and @("osm", "dem", "horizon", "ortho", "buildings") -notcontains $From) { continue }
    if ($s.id -eq "vines" -and @("trees", "build", "layouts", "refmap") -contains $From -and -not ($crops -and $From -eq "trees")) { continue }
    $run += $s
}
# optional data not downloaded yet: get them before the trees, which keep clear of the power lines. A chain that
# started after the trees places them again, only for the power lines and only if their download works
$powerNote = ""
$powerFile = Join-Path $mapDir "data\osm\power.json"
$needPower = $power -and -not $invented -and -not (Test-Path $powerFile)
$needFences = $fences -and -not $invented -and -not (Test-Path (Join-Path $mapDir "data\osm\barriers.json"))
if (($needPower -or $needFences) -and $From -ne "extras" -and ($run | Where-Object { @("trees", "build") -contains $_.id })) {
    $hadTrees = [bool]($run | Where-Object { $_.id -eq "trees" })
    $first = @("trees", "vines", "build") | Where-Object { $id = $_; $run | Where-Object { $_.id -eq $id } } | Select-Object -First 1
    $new = @()
    foreach ($s in $run) {
        if ($s.id -eq $first) {
            $new += $steps | Where-Object { $_.id -eq "extras" }
            if ($needPower -and -not $hadTrees) {
                $t = ($steps | Where-Object { $_.id -eq "trees" }).Clone(); $t.afterPower = $true
                $new += $t
                $powerNote = "note: the power lines are not downloaded yet: downloading them, then placing the trees again so that none stands under them"
            }
        }
        $new += $s
    }
    $run = $new
}
$installs = [bool]($run | Where-Object { @("build", "layouts") -contains $_.id })      # the steps that copy the track to AC
# what build_track.py would stop for: said now, before the downloads and the other steps run for nothing
$stop = ""
if ($run | Where-Object { $_.id -eq "build" }) {
    $stop = "$(& $py -c "import sys; sys.argv=['x']; sys.path.insert(0, 'tools'); import relayout; print(relayout.build_problem())")".Trim()
    if ($LASTEXITCODE -ne 0) { Write-Host "Could not read the config of $Map" -ForegroundColor Red; exit 1 }
}
# shared assets (textures, sprites) that a build reads: said now, not at the middle of the chain
if (-not $stop) {
    $missing = (& $py tools\fetch_assets.py --quick 2>&1 | Where-Object { $_ -match "missing|no pack" } | Select-Object -First 3) -join "; "
    if ($missing) { $stop = "shared assets not installed ($missing): run .venv\Scripts\python.exe tools\fetch_assets.py" }
}
Write-Host ("Steps: " + (($run | ForEach-Object { $_.id }) -join " -> ") + $(if (-not $installs) { "" } elseif ($NoInstall) { "  (not installed)" } else { "  + install in AC" }))
if ($stop) {
    Write-Host "Cannot build: $stop" -ForegroundColor Red       # the app reads this line of -DryRun
    if (-not $DryRun) { exit 1 }
}
if ($powerNote) { Write-Host $powerNote }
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
$commitPart = ""
if ($mapperGit) {
    $watch = @("tools"); if ($sameRepo) { $watch += $mapRel }
    $dirty = if (git status --porcelain -- @watch) { " +uncommitted changes" } else { "" }
    $commitPart = ", commit $((git rev-parse HEAD).Trim())$dirty"
}
# maps in a repository of their own (or in no repository): their commit goes after the mapper's
$mapsPart = ""
if (-not $sameRepo) {
    if ($mapsTop) {
        $mcommit = (git -C $mapsTop rev-parse HEAD).Trim()
        $mdirty = if (git -C $mapsTop status --porcelain -- "$mapRel") { " +uncommitted changes" } else { "" }
        $mapsPart = "; maps $mapsTop, branch $mbranch, commit $mcommit$mdirty"
    } else {
        $mapsPart = "; maps $workspace, not in git"
    }
}
# tools/build_registry.py reads this header and the "=== end:" / "FAILED in" lines: keep their format in step with it
Out-Log "=== $Map from $From, $(Get-Date -Format 'yyyy-MM-dd HH:mm')  ($root, branch $branch$commitPart$mapsPart)"
$w.WriteLine("Steps: " + (($run | ForEach-Object { $_.id }) -join " ") + $(if ($NoInstall) { " (not installed)" }))     # the GUI draws its progress from this log
$gitNotes | ForEach-Object { $w.WriteLine($_) }
if ($lockNote) { $w.WriteLine($lockNote) }
if ($powerNote) { $w.WriteLine($powerNote) }
$t0 = Get-Date
$ErrorActionPreference = "Continue"     # python writes warnings to stderr: they must not stop the chain
foreach ($s in $run) {
    if ($s.afterPower -and -not (Test-Path $powerFile)) { continue }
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
        # -From network would skip the photo and cadastre downloads that this chain had still to run
        $again = if ($s.id -eq "network" -and ($run | Where-Object { $_.id -eq "ortho" })) { "-Full" } else { "-From $($s.id)" }
        Out-Log "FAILED in $($s.id) (exit code $code, $min min). To go on from here: $again" "Red"
        Out-Log "Log: $log"
        $w.Close(); Update-Registry; exit 1
    }
    Out-Log "--- $($s.id) OK ($min min)" "Green"
}
$tot = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
Out-Log "=== end: $Map $(if ($From -eq 'layouts') { 'starts updated' } else { 'rebuilt' }) in $tot min$(if (-not $NoInstall -and $installs) { ' and installed in AC' })" "Green"
Out-Log "Log: $log"
$w.Close()
Update-Registry
