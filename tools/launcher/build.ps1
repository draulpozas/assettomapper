# Builds AssettoMapper.exe in the root of the repository with the C# compiler that comes with Windows.
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /optimize /target:exe "/win32icon:$root\docs\img\logo\AssettoMapper.ico" "/out:$root\AssettoMapper.exe" "$PSScriptRoot\AssettoMapper.cs"
exit $LASTEXITCODE
