# Shared helpers. Written for Windows PowerShell 5.1, which ships with Windows Server 2022.
$ErrorActionPreference = 'Stop'
$Services = @('IrrigationDSS-Web', 'IrrigationDSS-Worker')
$BackupTask = 'IrrigationDSS-Backup'

function Step($Text) { Write-Host "==> $Text" -ForegroundColor Cyan }

function Assert-Admin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this script in PowerShell opened with "Run as administrator".' }
}

# Runs a program and stops on failure. Native programs may write notices to stderr, which is not an error by itself.
function Invoke-Native {
    param([string]$File, [string[]]$Arguments, [string]$What, [switch]$Quiet)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & $File @Arguments 2>&1 | ForEach-Object { "$_" }; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $old }
    if ($code -ne 0) { throw "$What failed (exit code $code).`n$($out -join "`n")" }
    if (-not $Quiet) { $out | Where-Object { $_ } | ForEach-Object { Write-Host "    $_" } }
    return
}

function Get-NativeText {
    param([string]$File, [string[]]$Arguments, [string]$What)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & $File @Arguments 2>&1; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $old }
    if ($code -ne 0) { throw "$What failed (exit code $code).`n$($out -join "`n")" }
    return (($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n").Trim()
}

function New-Secret([int]$Length = 32) {
    $chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'.ToCharArray()
    $rng = New-Object Security.Cryptography.RNGCryptoServiceProvider
    $out = New-Object Text.StringBuilder
    $b = New-Object byte[] 1
    while ($out.Length -lt $Length) { $rng.GetBytes($b); if ($b[0] -lt 224) { [void]$out.Append($chars[$b[0] % 56]) } }
    return $out.ToString()
}

function Find-PgBin([string]$Given) {
    if ($Given) { if (Test-Path "$Given\psql.exe") { return $Given }; throw "psql.exe is not in $Given" }
    $dirs = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue | Where-Object { Test-Path "$($_.FullName)\bin\psql.exe" } | Sort-Object { [int]($_.Name -replace '\D', '') } -Descending
    if (-not $dirs) { throw 'PostgreSQL was not found. Install PostgreSQL 14 or later with the PostGIS bundle, or give -PgBin.' }
    return "$($dirs[0].FullName)\bin"
}

function Read-EnvFile([string]$Path) {
    $h = @{}
    foreach ($l in [IO.File]::ReadAllLines($Path)) { if ($l -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') { $h[$Matches[1]] = $Matches[2].Trim() } }
    return $h
}

function Get-DbInfo($Settings) {
    $m = [regex]::Match("$($Settings['IDSS_DATABASE_URL'])", '^postgresql\+psycopg://([^:]+):([^@]+)@([^:/]+):(\d+)/(.+)$')
    if (-not $m.Success) { throw 'IDSS_DATABASE_URL in .env could not be read' }
    return @{ User = $m.Groups[1].Value; Password = $m.Groups[2].Value; Host = $m.Groups[3].Value; Port = $m.Groups[4].Value; Name = $m.Groups[5].Value }
}

# Only administrators and the service account may read secrets and backups.
function Protect-Path([string]$Path, [string]$ServiceRights) {
    $dir = Test-Path $Path -PathType Container
    $i = if ($dir) { '(OI)(CI)' } else { '' }
    $a = @($Path, '/inheritance:r', '/grant:r', "*S-1-5-32-544:${i}F", "*S-1-5-18:${i}F")
    if ($ServiceRights) { $a += "*S-1-5-19:${i}$ServiceRights" }
    Invoke-Native icacls.exe $a "Setting permissions on $Path" -Quiet
}

function Stop-Dss { foreach ($s in $Services) { if (Get-Service $s -ErrorAction SilentlyContinue) { Stop-Service $s -Force } } }
function Start-Dss { foreach ($s in $Services) { Start-Service $s } }

function Wait-Healthy([int]$Port, [int]$Seconds = 120) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        try { $r = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 10; if ($r.status -eq 'ok') { return } } catch { Start-Sleep 3 }
    }
    throw "The portal did not answer on port $Port. See the logs folder."
}

# Creates the Python environment beside the application, offline when the package carries a wheels folder.
function Install-Python([string]$Python, [string]$Venv, [string]$App) {
    Invoke-Native $Python @('-m', 'venv', '--clear', $Venv) 'Creating the Python environment' -Quiet
    $a = @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', "$App\backend\requirements.txt")
    if (Test-Path "$App\wheels") { $a += @('--no-index', '--find-links', "$App\wheels") }
    Invoke-Native "$Venv\Scripts\python.exe" $a 'Installing Python packages'
}

function Copy-App([string]$Source, [string]$Target) {
    New-Item -ItemType Directory -Force $Target | Out-Null
    foreach ($d in 'backend', 'frontend\dist', 'deploy', 'docs', 'wheels') {
        if (Test-Path "$Source\$d") { New-Item -ItemType Directory -Force "$Target\$d" | Out-Null; Copy-Item "$Source\$d\*" "$Target\$d" -Recurse -Force }
    }
    Copy-Item "$Source\VERSION" $Target -Force
}

function Assert-Package([string]$Source) {
    if (-not (Test-Path "$Source\frontend\dist\index.html")) {
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw 'The web interface is not built. Use the release package (it includes it), or install Node.js 22 and run this again.' }
        Step 'Building the web interface'
        Push-Location "$Source\frontend"
        try { Invoke-Native npm.cmd @('ci', '--no-audit', '--no-fund') 'npm ci' -Quiet; Invoke-Native npm.cmd @('run', 'build') 'Web build' -Quiet } finally { Pop-Location }
    }
}
