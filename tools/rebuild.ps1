# Recompila un mapa con el código actual y lo instala en AC.
#
# Uso (desde cualquier sitio):
#   powershell -ExecutionPolicy Bypass -File "<carpeta del mapper>\tools\rebuild.ps1" <mapa> [opciones]
#
#   <mapa>          id del mapa (carpeta de maps/), p. ej. banco_pruebas
#   -From <paso>    empezar en otro paso: network, widths, terrain, trees, vines, build, refmap
#                   (por defecto trees, o terrain si la config tiene TREE_SHADOW; refmap = solo el mapa de referencia)
#   -Full           cadena completa desde network (cambios de red: TRANSITION_AUTO, INCLUDE, SEGMENT...)
#   -NoInstall      compila sin copiar a AC
#   -DryRun         solo dice qué haría (comprobación de ramas y pasos), sin ejecutar nada
#   -Force          seguir aunque haya ramas con cambios de este mapa que esta copia no tiene
#   -Registro       sin mapa: solo reescribe MAPAS_VERSIONES.txt (raíz de la copia principal) y sale
#
# Tras la build genera el mapa de referencia (maps/<mapa>/out/mapa_referencia.png): relieve, carreteras y pueblos.
# Si ese paso falla solo avisa: la build ya está hecha.
#
# Al acabar (bien o mal) reescribe MAPAS_VERSIONES.txt: qué versión de master usó la última build de cada mapa.
#
# Corre con prioridad BelowNormal, para en el primer fallo y deja el log en maps/<mapa>/rebuild_<fecha>.log.
# Si falla, se puede seguir desde ese paso con -From <paso>.
param(
    [Parameter(Position = 0)][string]$Map = "",
    [ValidateSet("network", "widths", "terrain", "trees", "vines", "build", "refmap")][string]$From = "",
    [switch]$Full,
    [switch]$NoInstall,
    [switch]$DryRun,
    [switch]$Force,
    [switch]$Registro
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {                 # worktree sin .venv propio: el de la copia principal del repositorio
    try { $common = git -C $root rev-parse --path-format=absolute --git-common-dir 2>$null } catch { $common = $null }
    if ($common -and $LASTEXITCODE -eq 0) {
        $mainPy = Join-Path (Split-Path -Parent $common.Trim()) ".venv\Scripts\python.exe"
        if (Test-Path $mainPy) { $py = $mainPy }
    }
}
$env:PYTHONIOENCODING = "utf-8"
function Update-Registry { & $py (Join-Path $root "tools\build_registry.py") 2>&1 | ForEach-Object { Write-Host "$_" } }
if ($Registro) { Update-Registry; exit 0 }
if (-not $Map) { Write-Host "Falta el mapa: rebuild.ps1 <mapa>  (o -Registro)" -ForegroundColor Red; exit 1 }
$mapDir = Join-Path $root "maps\$Map"
if (-not (Test-Path (Join-Path $mapDir "config.py"))) { Write-Host "No existe maps\$Map\config.py" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $py)) { Write-Host "No encuentro el entorno de Python ($py)" -ForegroundColor Red; exit 1 }
if (-not (Test-Path (Join-Path $mapDir "data"))) {
    Write-Host "maps\$Map no tiene datos descargados (data\) en esta copia: $root" -ForegroundColor Red; exit 1
}

# --- 1. ramas con cambios de este mapa (config, red, anchos…) que esta copia no tiene
$branch = (git rev-parse --abbrev-ref HEAD).Trim()
$pending = @()
foreach ($b in (git for-each-ref --format="%(refname:short)" refs/heads)) {
    $b = $b.Trim()
    if ($b -eq $branch) { continue }
    git diff --quiet "HEAD...$b" -- "maps/$Map"           # lo que la rama cambia del mapa desde que se separó
    if ($LASTEXITCODE -eq 0) { continue }
    $n = [int](git rev-list --count --no-merges "HEAD..$b" -- "maps/$Map")
    $files = (git diff --name-only "HEAD...$b" -- "maps/$Map" | ForEach-Object { $_ -replace "^maps/$Map/", "" }) -join ", "
    $pending += "  $b : $n commit(s); cambia $files"
}
Write-Host "Copia: $root  (rama $branch, $((git log -1 --format='%h %cs') ))"
if ($pending.Count -gt 0) {
    Write-Host "Hay ramas con cambios de este mapa que esta copia no tiene:" -ForegroundColor Yellow
    $pending | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
    if (-not $Force) {
        Write-Host "Si recompilas ahora, el mapa sale sin esos cambios. Intégralos antes, o repite con -Force." -ForegroundColor Yellow
        if (-not $DryRun) { exit 1 }
    }
}

# --- 2. qué pasos tocan, según la config del mapa
$env:ASSETTOMAPPER_MAP = $Map
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$probe = "import sys; sys.argv=['x']; sys.path.insert(0, 'tools'); import mapcfg as M; " +
         "g=lambda k: getattr(M.C, k, None) is not None; print(int(g('TREE_SHADOW')), int(g('VINEYARDS')))"
$flags = (& $py -c $probe).Trim().Split(" ")
if ($LASTEXITCODE -ne 0) { Write-Host "No se pudo leer la config de $Map" -ForegroundColor Red; exit 1 }
$shadow = $flags[0] -eq "1"; $vines = $flags[1] -eq "1"

$build = @("tools\build_track.py"); if (-not $NoInstall) { $build += "--install" }
$steps = @(
    @{ id = "network"; args = @("tools\network.py") },
    @{ id = "widths";  args = @("tools\road_widths.py") },
    @{ id = "terrain"; args = @("tools\terrain_tex.py") },
    @{ id = "trees";   args = @("tools\trees.py") },
    @{ id = "vines";   args = @("tools\vineyards.py"); skip = (-not $vines) },
    @{ id = "build";   args = $build },
    @{ id = "refmap";  args = @("tools
eference_map.py"); soft = $true }   # mapa de referencia (out/mapa_referencia.png)
)
if (-not $From) { $From = if ($Full) { "network" } elseif ($shadow) { "terrain" } else { "trees" } }
# sin cambio de red, los viñedos no cambian: solo se rehacen en la cadena completa o si se pide empezar antes de trees
$run = @(); $on = $false
foreach ($s in $steps) {
    if ($s.id -eq $From) { $on = $true }
    if (-not $on -or $s.skip) { continue }
    if ($s.id -eq "vines" -and @("network", "widths", "terrain") -notcontains $From) { continue }
    $run += $s
}
Write-Host ("Pasos: " + (($run | ForEach-Object { $_.id }) -join " -> ") + $(if (-not ($run | Where-Object { $_.id -eq 'build' })) { "" } elseif ($NoInstall) { "  (sin instalar)" } else { "  + instalar en AC" }))
if ($DryRun) { Write-Host "(simulación: no se ejecuta nada)"; exit 0 }

# --- 3. ejecutar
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
$dirty = if (git status --porcelain -- tools "maps/$Map") { " +cambios sin commit" } else { "" }
# esta cabecera la lee tools/build_registry.py: no cambiar su formato
Out-Log "=== $Map desde $From, $(Get-Date -Format 'yyyy-MM-dd HH:mm')  ($root, rama $branch, código $commit$dirty)"
$t0 = Get-Date
$ErrorActionPreference = "Continue"     # python escribe avisos en stderr: no deben parar la cadena
foreach ($s in $run) {
    $ts = Get-Date
    Out-Log "=== $($s.id)  $(Get-Date -Format HH:mm:ss)" "Cyan"
    $a = $s.args + @("--map", $Map)
    & $py @a 2>&1 | ForEach-Object { Out-Log "$_" }
    $code = $LASTEXITCODE
    $min = [math]::Round(((Get-Date) - $ts).TotalMinutes, 1)
    if ($code -ne 0 -and $s.soft) {
        Out-Log "AVISO: $($s.id) ha fallado (código $code); la build está bien. Para repetirlo: -From $($s.id)" "Yellow"
        continue
    }
    if ($code -ne 0) {
        Out-Log "FALLO en $($s.id) (código $code, $min min). Para seguir desde aquí: -From $($s.id)" "Red"
        Out-Log "Log: $log"
        $w.Close(); Update-Registry; exit 1
    }
    Out-Log "--- $($s.id) OK ($min min)" "Green"
}
$tot = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
Out-Log "=== fin: $Map recompilado en $tot min$(if (-not $NoInstall -and ($run | Where-Object { $_.id -eq 'build' })) { ' e instalado en AC' })" "Green"
Out-Log "Log: $log"
$w.Close()
Update-Registry
