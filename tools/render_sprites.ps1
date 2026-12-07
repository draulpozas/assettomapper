# Renderiza en Blender los sprites de los modelos de assets/polyhaven (o de un .blend) que falten en assets/sprites.
#   powershell -File tools\render_sprites.ps1 [-TopOnly] [-Res 1024] modelo [modelo ...]
# modelo = carpeta de assets/polyhaven (con <modelo>.gltf) o ruta a un .blend (assets/procedural/<modelo>.blend).
# -TopOnly: solo las vistas cenitales (<modelo>_<n>_top.png) de modelos ya renderizados de lado.
# -LeafMask: solo las máscaras de hojas (<modelo>_<n>_<vista>_leaf.png) para teñir solo la copa (trees.py).
[CmdletBinding(PositionalBinding = $false)]
param([Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Models, [switch]$TopOnly, [switch]$LeafMask, [int]$Res = 1024)
$root = Resolve-Path "$PSScriptRoot\.."
(Get-Process -Id $PID).PriorityClass = "BelowNormal"
$blender = "C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"   # o el "blender" de settings.json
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
Write-Output "=== fin $(Get-Date -Format HH:mm:ss)"
