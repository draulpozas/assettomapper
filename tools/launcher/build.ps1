# Builds AssettoMapper.exe (starts the app) and AssettoMapper-Setup.exe (installs what it needs) in the root of the
# repository, with the C# compiler that comes with Windows.
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$ico = "/win32icon:$root\docs\img\logo\AssettoMapper.ico"
& $csc /nologo /optimize /target:exe $ico "/out:$root\AssettoMapper.exe" "$PSScriptRoot\AssettoMapper.cs"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $csc /nologo /optimize /target:winexe $ico /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "/out:$root\AssettoMapper-Setup.exe" "$PSScriptRoot\Setup.cs"
exit $LASTEXITCODE
