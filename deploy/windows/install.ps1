<#
.SYNOPSIS
  Installs the Irrigation DSS on Windows Server 2022 (or Windows 10/11) as two Windows services.
.EXAMPLE
  .\install.ps1 -WithDemoData
.EXAMPLE
  .\install.ps1 -ConfigureIIS -HostName dss.example.gov.in -CertThumbprint 0123...
#>
[CmdletBinding()]
param(
    [string]$InstallDir = 'C:\IrrigationDSS',
    [string]$PythonExe,
    [string]$PgBin,
    [string]$PgHost = '127.0.0.1',
    [int]$PgPort = 5432,
    [string]$PgSuperUser = 'postgres',
    [Security.SecureString]$PgSuperPassword,
    [string]$DbName = 'idss',
    [string]$AdminUser = 'admin',
    [Security.SecureString]$AdminPassword,
    [int]$Port = 8080,
    [ValidateRange(1, 32)][int]$Workers = 4,
    [switch]$WithDemoData,
    [switch]$RequireMfa,
    [switch]$ConfigureIIS,
    [string]$HostName = '',
    [string]$CertThumbprint
)
. "$PSScriptRoot\common.ps1"
Assert-Admin
$src = (Resolve-Path "$PSScriptRoot\..\..").Path
$app = "$InstallDir\app"; $venv = "$InstallDir\venv"; $envFile = "$InstallDir\.env"
if (Test-Path $envFile) { throw "$InstallDir already has an installation. Use update.ps1." }
if ($DbName -notmatch '^[a-z][a-z0-9_]{0,40}$') { throw 'DbName may use lower-case letters, digits and _' }
if ($ConfigureIIS -and -not ($HostName -and $CertThumbprint)) { throw '-ConfigureIIS needs -HostName and -CertThumbprint (a certificate in LocalMachine\My).' }
function Plain([Security.SecureString]$s) { return (New-Object Net.NetworkCredential('', $s)).Password }

Step 'Checking prerequisites'
if (-not $PythonExe) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) { try { $PythonExe = Get-NativeText py.exe @('-3.12', '-c', 'import sys;print(sys.executable)') 'Finding Python' } catch { $PythonExe = $null } }
    if (-not $PythonExe) { throw 'Python 3.12 (64-bit) was not found. Install it for all users, or give -PythonExe.' }
}
$v = Get-NativeText $PythonExe @('-c', "import sys,struct;print('%d.%d %d'%(sys.version_info[0],sys.version_info[1],struct.calcsize('P')*8))") 'Checking Python'
if ($v -ne '3.12 64') { throw "Python 3.12 64-bit is needed, found $v" }
if ($PythonExe -like 'C:\Users\*') { throw 'Python is installed for one user only, so the service account cannot run it. Reinstall Python 3.12 with "Install for all users".' }
$PgBin = Find-PgBin $PgBin
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "Port $Port is in use. Choose another with -Port." }
Assert-Package $src
if (-not $PgSuperPassword) { $PgSuperPassword = Read-Host "Password of the PostgreSQL user $PgSuperUser" -AsSecureString }
if (-not $AdminPassword) { $AdminPassword = Read-Host "New password for the portal administrator '$AdminUser' (12+ characters)" -AsSecureString }
$pw = Plain $AdminPassword
$kinds = @(($pw -cmatch '[a-z]'), ($pw -cmatch '[A-Z]'), ($pw -match '\d'), ($pw -match '[^a-zA-Z0-9]')) | Where-Object { $_ }
if ($pw.Length -lt 12 -or @($kinds).Count -lt 3 -or $pw.ToLower().Contains($AdminUser.ToLower())) {
    throw 'The administrator password needs 12 or more characters and three of: lower case, upper case, digit, symbol. It must not contain the user name.' }
# from here on the script makes changes, so say how to start again if a later step fails
trap { Write-Host "Installation stopped. To start again, delete $InstallDir and drop the database '$DbName' if they were created, then run install.ps1." -ForegroundColor Red; break }

$pg = @('-w', '-h', $PgHost, '-p', "$PgPort", '-U', $PgSuperUser, '-v', 'ON_ERROR_STOP=1', '-X', '-q')
$callerPw = $env:PGPASSWORD
$env:PGPASSWORD = Plain $PgSuperPassword
try {
    $ver = Get-NativeText "$PgBin\psql.exe" ($pg + @('-d', 'postgres', '-Atc', 'show server_version_num')) 'Connecting to PostgreSQL'
    if ([int]$ver -lt 140000) { throw 'PostgreSQL 14 or later is needed.' }
    if ((Get-NativeText "$PgBin\psql.exe" ($pg + @('-d', 'postgres', '-Atc', "select count(*) from pg_available_extensions where name='postgis'")) 'Checking PostGIS') -ne '1') {
        throw 'PostGIS is not installed in this PostgreSQL. Add it with StackBuilder (Spatial Extensions) or the OSGeo bundle.' }
    if ((Get-NativeText "$PgBin\psql.exe" ($pg + @('-d', 'postgres', '-Atc', "select count(*) from pg_database where datname='$DbName'")) 'Checking the database') -ne '0') {
        throw "A database named $DbName exists. Choose another with -DbName, or drop it if it is not needed." }

    Step "Copying files to $InstallDir"
    Copy-App $src $app
    foreach ($d in 'data', 'logs', 'backups', 'services') { New-Item -ItemType Directory -Force "$InstallDir\$d" | Out-Null }
    Step 'Installing Python packages'
    Install-Python $PythonExe $venv $app
    $py = "$venv\Scripts\python.exe"

    Step "Creating database $DbName"
    $dbPass = New-Secret 32
    $role = $DbName
    # the statement goes through standard input, so the password does not appear in the process list
    $sql = "do `$x`$ begin if not exists (select 1 from pg_roles where rolname='$role') then create role $role login; end if; end `$x`$; alter role $role login nosuperuser password '$dbPass';"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $out = $sql | & "$PgBin\psql.exe" @pg -d postgres 2>&1; $code = $LASTEXITCODE; $ErrorActionPreference = $old
    if ($code -ne 0) { throw "Creating the database user failed: $out" }
    Invoke-Native "$PgBin\createdb.exe" @('-w', '-h', $PgHost, '-p', "$PgPort", '-U', $PgSuperUser, '-O', $role, '-E', 'UTF8', '-T', 'template0', $DbName) 'Creating the database' -Quiet
    Invoke-Native "$PgBin\psql.exe" ($pg + @('-d', $DbName, '-c', 'create extension if not exists postgis')) 'Adding PostGIS' -Quiet
} finally { $env:PGPASSWORD = $callerPw }

Step 'Writing settings'
Push-Location "$app\backend"
try { $key = Get-NativeText $py @('-m', 'app.manage', 'generate-key') 'Creating the encryption key' } finally { Pop-Location }
$mfa = if ($WithDemoData -and -not $RequireMfa) { 'false' } else { 'true' }
$lines = @(
    "IDSS_DATABASE_URL=postgresql+psycopg://${role}:${dbPass}@${PgHost}:${PgPort}/${DbName}",
    "IDSS_SECRET_KEY=$key", "IDSS_DATA_DIR=$InstallDir\data", "IDSS_FRONTEND_DIR=$app\frontend\dist",
    "IDSS_COOKIE_SECURE=$(if ($ConfigureIIS) { 'true' } else { 'false' })", "IDSS_REQUIRE_MFA=$mfa",
    "IDSS_DB_POOL_SIZE=$([Math]::Max(3, [Math]::Floor(80 / $Workers)))", "IDSS_ASSISTANT_ENABLED=true",
    '# Optional raster map background approved by the department, for example https://maps.example.gov.in/{z}/{x}/{y}.png', 'IDSS_BASEMAP_URL=',
    '# Used by the scripts in deploy\windows', "DSS_PORT=$Port", "DSS_PG_BIN=$PgBin", "DSS_PYTHON=$PythonExe")
[IO.File]::WriteAllLines($envFile, $lines, (New-Object Text.UTF8Encoding($false)))
Protect-Path $envFile 'R'
foreach ($d in 'data', 'logs', 'services') { Protect-Path "$InstallDir\$d" 'M' }
Protect-Path "$InstallDir\backups" ''

Step 'Creating tables and reference data'
$env:IDSS_ENV_FILE = $envFile; $env:PYTHONUTF8 = '1'
$env:IDSS_ADMIN_PASSWORD = $pw
Push-Location "$app\backend"
try {
    Invoke-Native $py @('-m', 'app.manage', 'migrate') 'Database migration' -Quiet
    Invoke-Native $py @('-m', 'app.manage', 'seed') 'Loading reference data' -Quiet
    Invoke-Native $py @('-m', 'app.manage', 'create-admin', '--username', $AdminUser) 'Creating the administrator'
    if ($WithDemoData) {
        Step 'Loading the synthetic pilot canal (demo data)'
        $demo = "$InstallDir\demo-users.txt"
        [IO.File]::WriteAllText($demo, '')
        Protect-Path $demo ''
        [IO.File]::WriteAllText($demo, (Get-NativeText $py @('-m', 'app.manage', 'load-demo') 'Loading demo data'))
        Invoke-Native $py @('-m', 'app.manage', 'run-jobs', '--train') 'First calculations' -Quiet
        Write-Host "    Demo user names and their shared password are in $demo" -ForegroundColor Yellow
    }
} finally { $env:IDSS_ADMIN_PASSWORD = $null; $env:IDSS_ENV_FILE = $null; Pop-Location }

Step 'Registering Windows services'
$cmds = @{
    'IrrigationDSS-Web'    = "-m uvicorn app.main:app --host 127.0.0.1 --port $Port --workers $Workers --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-server-header --no-access-log"
    'IrrigationDSS-Worker' = '-m app.worker'
}
foreach ($s in $Services) {
    $exe = "$InstallDir\services\$s.exe"
    Copy-Item "$app\deploy\windows\bin\WinSW.exe" $exe -Force
    $xml = @"
<service>
  <id>$s</id>
  <name>$($s -replace '-', ' ')</name>
  <description>UP Irrigation Decision Support System</description>
  <executable>$py</executable>
  <arguments>$($cmds[$s])</arguments>
  <workingdirectory>$app\backend</workingdirectory>
  <env name="IDSS_ENV_FILE" value="$envFile"/>
  <env name="PYTHONUTF8" value="1"/>
  <env name="PYTHONDONTWRITEBYTECODE" value="1"/>
  <startmode>Automatic</startmode>
  <delayedAutoStart>true</delayedAutoStart>
  <onfailure action="restart" delay="10 sec"/>
  <onfailure action="restart" delay="60 sec"/>
  <resetfailure>1 hour</resetfailure>
  <stoptimeout>30 sec</stoptimeout>
  <logpath>$InstallDir\logs</logpath>
  <log mode="roll-by-size"><sizeThreshold>10240</sizeThreshold><keepFiles>8</keepFiles></log>
</service>
"@
    [IO.File]::WriteAllText("$InstallDir\services\$s.xml", $xml, (New-Object Text.UTF8Encoding($false)))
    Invoke-Native $exe @('install') "Registering $s" -Quiet
    # low-privilege account: it can read the application and write only data and logs
    Invoke-Native sc.exe @('config', $s, 'obj=', 'NT AUTHORITY\LocalService') "Setting the account of $s" -Quiet
}
Start-Dss
Wait-Healthy $Port

Step 'Scheduling the nightly backup'
$act = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$app\deploy\windows\backup.ps1`" -InstallDir `"$InstallDir`""
$trg = New-ScheduledTaskTrigger -Daily -At '01:30'
Register-ScheduledTask -TaskName $BackupTask -Action $act -Trigger $trg -User 'SYSTEM' -RunLevel Highest -Force | Out-Null

if ($ConfigureIIS) { & "$PSScriptRoot\configure-iis.ps1" -Port $Port -HostName $HostName -CertThumbprint $CertThumbprint }

Write-Host ''
Write-Host "Installed version $(Get-Content "$app\VERSION")." -ForegroundColor Green
if ($ConfigureIIS) { Write-Host "Open https://$HostName" } else { Write-Host "Open http://localhost:$Port on this server. For other computers, set up HTTPS: configure-iis.ps1" }
if ($mfa -eq 'false') { Write-Host "MFA is off for this demo. Before real use, set IDSS_REQUIRE_MFA=true in $envFile and restart the services." -ForegroundColor Yellow }
