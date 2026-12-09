param([string]$Python='python.exe')
$ErrorActionPreference='Stop'
$src=$PSScriptRoot
$base=Split-Path $src
$build=Join-Path $base 'Build'
New-Item -ItemType Directory -Path $build -Force | Out-Null
$csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$launch=Join-Path $build 'Ally Companion.exe'
$icon=Join-Path $src 'Ally Modes\Icons\Companion Tray Dark.ico'
$runtime=Join-Path $src 'PythonRuntime.cs'
& $csc /nologo /platform:x64 /target:winexe /main:Launcher /define:COMPANION_LAUNCHER /reference:System.IO.Compression.dll /reference:System.Drawing.dll "/win32icon:$icon" "/out:$launch" $runtime (Join-Path $src 'Launcher.cs') (Join-Path $src 'Installer.cs')
if ($LASTEXITCODE -ne 0) {throw 'Launcher compilation failed'}
& $Python -B (Join-Path $src 'pack_payload.py') $src $build
if ($LASTEXITCODE -ne 0) {throw 'Payload failed'}
$zip=Join-Path $build 'payload.zip'
$installer=Join-Path $base 'Ally Companion Beta Setup.exe'
& $csc /nologo /platform:x64 /target:winexe /reference:System.IO.Compression.dll /reference:System.Drawing.dll "/win32icon:$icon" "/resource:$zip,payload.zip" "/out:$installer" $runtime (Join-Path $src 'Installer.cs')
if ($LASTEXITCODE -ne 0) {throw 'Installer compilation failed'}
& $Python -B (Join-Path $src 'pack_update.py') $src $build $base
if ($LASTEXITCODE -ne 0) {throw 'Update asset validation failed'}
Get-FileHash -LiteralPath $installer -Algorithm SHA256
