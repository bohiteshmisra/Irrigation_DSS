<#
.SYNOPSIS
  Removes the Windows services, the IIS site and the backup task. The database, data and backups are kept.
#>
[CmdletBinding()]
param([string]$InstallDir = 'C:\IrrigationDSS', [string]$SiteName = 'IrrigationDSS')
. "$PSScriptRoot\common.ps1"
Assert-Admin
Stop-Dss
foreach ($s in $Services) { if (Get-Service $s -ErrorAction SilentlyContinue) { Invoke-Native "$InstallDir\services\$s.exe" @('uninstall') "Removing $s" -Quiet } }
Unregister-ScheduledTask -TaskName $BackupTask -Confirm:$false -ErrorAction SilentlyContinue
if (Get-Module -ListAvailable WebAdministration) { Import-Module WebAdministration; if (Get-Website -Name $SiteName) { Remove-Website -Name $SiteName } }
Write-Host "Services removed. Files stay in $InstallDir and the database is untouched." -ForegroundColor Green
