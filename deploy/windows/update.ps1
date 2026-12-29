<#
.SYNOPSIS
  Updates an installation from a newer package. Takes a backup first; run it from the new package folder.
#>
[CmdletBinding()]
param([string]$InstallDir = 'C:\IrrigationDSS')
. "$PSScriptRoot\common.ps1"
Assert-Admin
$src = (Resolve-Path "$PSScriptRoot\..\..").Path; $app = "$InstallDir\app"
if ($src -eq (Resolve-Path $app).Path) { throw 'Run update.ps1 from the new package folder, not from the installed copy.' }
$cfg = Read-EnvFile "$InstallDir\.env"
Assert-Package $src
Step "Backing up version $(Get-Content "$app\VERSION")"
& "$PSScriptRoot\backup.ps1" -InstallDir $InstallDir
Step "Installing version $(Get-Content "$src\VERSION")"
Stop-Dss
$prev = "$InstallDir\app_previous"
if (Test-Path $prev) { Remove-Item $prev -Recurse -Force }
Rename-Item $app $prev
try {
    Copy-App $src $app
    Install-Python $cfg['DSS_PYTHON'] "$InstallDir\venv" $app
    $env:IDSS_ENV_FILE = "$InstallDir\.env"; $env:PYTHONUTF8 = '1'
    Push-Location "$app\backend"
    try { foreach ($c in 'migrate', 'seed') { Invoke-Native "$InstallDir\venv\Scripts\python.exe" @('-m', 'app.manage', $c) $c -Quiet } } finally { Pop-Location; $env:IDSS_ENV_FILE = $null }
    Start-Dss
    Wait-Healthy ([int]$cfg['DSS_PORT'])
} catch {
    Write-Host 'The update failed. Returning to the previous version.' -ForegroundColor Red
    Stop-Dss
    if (Test-Path $app) { Remove-Item $app -Recurse -Force }
    Rename-Item $prev $app
    Install-Python $cfg['DSS_PYTHON'] "$InstallDir\venv" $app
    Start-Dss
    Write-Host 'If the database had already changed, also run restore.ps1 with the backup just taken.' -ForegroundColor Yellow
    throw
}
Write-Host "Updated to $(Get-Content "$app\VERSION")" -ForegroundColor Green
