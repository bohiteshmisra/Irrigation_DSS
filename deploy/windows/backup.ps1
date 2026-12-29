<#
.SYNOPSIS
  Backs up the database, photos and settings, checks that the dump can be read, and removes old backups.
#>
[CmdletBinding()]
param([string]$InstallDir = 'C:\IrrigationDSS', [string]$Destination, [ValidateRange(1, 3650)][int]$KeepDays = 30)
. "$PSScriptRoot\common.ps1"
Assert-Admin
$cfg = Read-EnvFile "$InstallDir\.env"; $db = Get-DbInfo $cfg; $bin = $cfg['DSS_PG_BIN']
if (-not $Destination) { $Destination = "$InstallDir\backups" }
$dir = "$Destination\dss_$(Get-Date -Format yyyyMMdd_HHmmss)"
New-Item -ItemType Directory -Force $dir | Out-Null
Protect-Path $dir ''
$callerPw = $env:PGPASSWORD
$env:PGPASSWORD = $db.Password
try {
    Invoke-Native "$bin\pg_dump.exe" @('-w', '-h', $db.Host, '-p', $db.Port, '-U', $db.User, '-Fc', '-f', "$dir\database.dump", $db.Name) 'Database backup' -Quiet
    Invoke-Native "$bin\pg_restore.exe" @('--list', '-f', "$dir\contents.txt", "$dir\database.dump") 'Checking the backup' -Quiet
} catch { Remove-Item $dir -Recurse -Force; throw } finally { $env:PGPASSWORD = $callerPw }
if (Get-ChildItem "$InstallDir\data" -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1) { Compress-Archive "$InstallDir\data\*" "$dir\data.zip" }
Copy-Item "$InstallDir\.env" "$dir\settings.env"
Copy-Item "$InstallDir\app\VERSION" $dir
(Get-FileHash "$dir\database.dump" -Algorithm SHA256).Hash | Set-Content "$dir\database.sha256" -Encoding ASCII
Get-ChildItem $Destination -Directory -Filter 'dss_*' | Where-Object { $_.Name -match '^dss_\d{8}_\d{6}$' -and $_.FullName -ne $dir -and $_.CreationTime -lt (Get-Date).AddDays(-$KeepDays) } | Remove-Item -Recurse -Force
Write-Host "Backup saved: $dir" -ForegroundColor Green
