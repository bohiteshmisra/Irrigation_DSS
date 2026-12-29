<#
.SYNOPSIS
  Restores a backup into a new database, then switches to it. The present database is kept under another name.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BackupDir,
    [string]$InstallDir = 'C:\IrrigationDSS',
    [string]$PgSuperUser = 'postgres',
    [Security.SecureString]$PgSuperPassword,
    [switch]$Force
)
. "$PSScriptRoot\common.ps1"
Assert-Admin
$cfg = Read-EnvFile "$InstallDir\.env"; $db = Get-DbInfo $cfg; $bin = $cfg['DSS_PG_BIN']
$dump = "$BackupDir\database.dump"
if (-not (Test-Path $dump)) { throw "No database.dump in $BackupDir" }
if ((Get-FileHash $dump -Algorithm SHA256).Hash -ne (Get-Content "$BackupDir\database.sha256").Trim()) { throw 'The backup file does not match its checksum. Use another backup.' }
if (-not $Force -and (Read-Host "Replace the live data with the backup $(Split-Path $BackupDir -Leaf)? Type YES") -cne 'YES') { Write-Host 'Nothing was changed.'; return }
if (-not $PgSuperPassword) { $PgSuperPassword = Read-Host "Password of the PostgreSQL user $PgSuperUser" -AsSecureString }
$stamp = Get-Date -Format yyyyMMdd_HHmmss
$new = "$($db.Name)_new_$stamp"; $kept = "$($db.Name)_before_$stamp"
$c = @('-w', '-h', $db.Host, '-p', $db.Port, '-U', $PgSuperUser)
$callerPw = $env:PGPASSWORD
$env:PGPASSWORD = (New-Object Net.NetworkCredential('', $PgSuperPassword)).Password
try {
    Step 'Restoring into a new database'
    Invoke-Native "$bin\createdb.exe" ($c + @('-O', $db.User, '-E', 'UTF8', '-T', 'template0', $new)) 'Creating the database' -Quiet
    Invoke-Native "$bin\pg_restore.exe" ($c + @('-d', $new, '--exit-on-error', '-j', '4', $dump)) 'Restoring' -Quiet
    Step 'Switching to the restored database'
    Stop-Dss
    $q = "select pg_terminate_backend(pid) from pg_stat_activity where datname='$($db.Name)' and pid <> pg_backend_pid()"
    Invoke-Native "$bin\psql.exe" ($c + @('-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', 'postgres', '-c', $q, '-c', "alter database $($db.Name) rename to $kept", '-c', "alter database $new rename to $($db.Name)")) 'Switching databases' -Quiet
} finally { $env:PGPASSWORD = $callerPw }
if (Test-Path "$BackupDir\data.zip") { Expand-Archive "$BackupDir\data.zip" "$InstallDir\data" -Force }
$bk = Read-EnvFile "$BackupDir\settings.env"
if ($bk['IDSS_SECRET_KEY'] -ne $cfg['IDSS_SECRET_KEY']) {
    # stored MFA secrets can only be read with the key they were saved with
    $t = [IO.File]::ReadAllText("$InstallDir\.env").Replace("IDSS_SECRET_KEY=$($cfg['IDSS_SECRET_KEY'])", "IDSS_SECRET_KEY=$($bk['IDSS_SECRET_KEY'])")
    [IO.File]::WriteAllText("$InstallDir\.env", $t, (New-Object Text.UTF8Encoding($false)))
}
$env:IDSS_ENV_FILE = "$InstallDir\.env"; $env:PYTHONUTF8 = '1'
Push-Location "$InstallDir\app\backend"
try {
    Invoke-Native "$InstallDir\venv\Scripts\python.exe" @('-m', 'app.manage', 'migrate') 'Bringing the backup up to this version' -Quiet
    Invoke-Native "$InstallDir\venv\Scripts\python.exe" @('-m', 'app.manage', 'verify-audit') 'Audit log check'
} finally { Pop-Location; $env:IDSS_ENV_FILE = $null }
Start-Dss
Wait-Healthy ([int]$cfg['DSS_PORT'])
Write-Host "Restored. The earlier database is kept as $kept; drop it when it is no longer needed." -ForegroundColor Green
