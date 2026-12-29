<#
.SYNOPSIS
  Builds the offline installation package. Needs internet access, Python 3.12 and Node.js 22 on the build machine.
#>
[CmdletBinding()]
param([string]$PythonExe = 'python', [string]$OutDir)
. "$PSScriptRoot\common.ps1"
$src = (Resolve-Path "$PSScriptRoot\..\..").Path
if (-not $OutDir) { $OutDir = "$src\out" }
$ver = (Get-Content "$src\VERSION").Trim(); $name = "Irrigation_DSS-$ver-windows-x64"
if (Test-Path "$src\frontend\dist") { Remove-Item "$src\frontend\dist" -Recurse -Force }
Assert-Package $src
$stage = "$OutDir\$name"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
Copy-App $src $stage
Copy-Item "$src\README.md" $stage
Get-ChildItem $stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Step 'Downloading Python packages for offline use'
Invoke-Native $PythonExe @('-m', 'pip', 'download', '-q', '--only-binary=:all:', '-r', "$src\backend\requirements.txt", '-d', "$stage\wheels") 'Downloading packages' -Quiet
$zip = "$OutDir\$name.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, 'Optimal', $true)
"$((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower())  $name.zip" | Set-Content "$zip.sha256" -Encoding ASCII
Write-Host "Package: $zip" -ForegroundColor Green
