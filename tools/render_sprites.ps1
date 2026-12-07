# Renders in Blender the sprites of the models in assets/polyhaven (or of a .blend) missing from assets/sprites.
#   powershell -File tools\render_sprites.ps1 [-TopOnly] [-Res 1024] model [model ...]
# model = folder in assets/polyhaven (with <model>.gltf) or path to a .blend (assets/procedural/<model>.blend).
# -TopOnly: only the overhead views (<model>_<n>_top.png) of models already rendered from the side.
# -LeafMask: only the leaf masks (<model>_<n>_<view>_leaf.png) to tint only the canopy (trees.py).
[CmdletBinding(PositionalBinding = $false)]
param([Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Models, [switch]$TopOnly, [switch]$LeafMask, [int]$Res = 1024)
$root = Resolve-Path "$PSScriptRoot\.."
(Get-Process -Id $PID).PriorityClass = "BelowNormal"
$blender = "C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"   # or the "blender" of settings.json
if (Test-Path "$root\settings.json") { $s = Get-Content -Raw "$root\settings.json" | ConvertFrom-Json; if ($s.blender) { $blender = $s.blender } }
foreach ($m in $Models) {
    if ($m.EndsWith(".blend")) { $src = (Resolve-Path $m).Path; $name = [IO.Path]::GetFileNameWithoutExtension($m) }
    else { $src = "$root\assets\polyhaven\$m\$m.gltf"; $name = $m }
    $prefix = "$root\assets\sprites\$name"
    $a = @("-b", "--factory-startup", "-P", "$root\tools\blender_sprites.py", "--", $src, $prefix, "$Res")
    if ($TopOnly) { $a += "--top-only" }
    if ($LeafMask) { $a += "--leaf-mask" }
    Write-Output "=== $name $(Get-Date -Format HH:mm:ss)"
    & $blender @a | Select-String -Pattern "SPRITE_OK|VARIANTS|Error|Traceback"
}
Write-Output "=== end $(Get-Date -Format HH:mm:ss)"
