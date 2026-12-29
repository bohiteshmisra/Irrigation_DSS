<#
.SYNOPSIS
  Publishes the portal through IIS as an HTTPS reverse proxy. Needs the URL Rewrite and Application Request Routing modules.
#>
[CmdletBinding()]
param(
    [int]$Port = 8080,
    [Parameter(Mandatory)][string]$HostName,
    [Parameter(Mandatory)][string]$CertThumbprint,
    [string]$InstallDir = 'C:\IrrigationDSS',
    [string]$SiteName = 'IrrigationDSS'
)
. "$PSScriptRoot\common.ps1"
Assert-Admin
$CertThumbprint = $CertThumbprint -replace '[^0-9A-Fa-f]', ''
if (-not (Test-Path "Cert:\LocalMachine\My\$CertThumbprint")) { throw "Certificate $CertThumbprint is not in LocalMachine\My. Import it first." }
Step 'Enabling IIS'
if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) { Install-WindowsFeature Web-Server, Web-Mgmt-Console | Out-Null }
else { Enable-WindowsOptionalFeature -Online -All -NoRestart -FeatureName IIS-WebServerRole, IIS-ManagementConsole | Out-Null }
if (-not (Test-Path "$env:windir\System32\inetsrv\rewrite.dll")) { throw 'Install the IIS URL Rewrite module from https://www.iis.net/downloads/microsoft/url-rewrite, then run configure-iis.ps1 again.' }
Import-Module WebAdministration
if (-not (Get-WebConfiguration -PSPath 'MACHINE/WEBROOT/APPHOST' -Filter 'system.webServer/proxy' -ErrorAction SilentlyContinue)) { throw 'Install Application Request Routing from https://www.iis.net/downloads/microsoft/application-request-routing, then run configure-iis.ps1 again.' }

Step "Configuring site $SiteName"
$root = "$InstallDir\iis"
New-Item -ItemType Directory -Force $root | Out-Null
$xml = @"
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <rule name="HTTPS only" stopProcessing="true">
          <match url="(.*)" />
          <conditions><add input="{HTTPS}" pattern="off" /></conditions>
          <action type="Redirect" url="https://$HostName/{R:1}" redirectType="Permanent" />
        </rule>
        <rule name="Portal" stopProcessing="true">
          <match url="(.*)" />
          <action type="Rewrite" url="http://127.0.0.1:$Port/{R:1}" />
        </rule>
      </rules>
    </rewrite>
    <security><requestFiltering removeServerHeader="true"><requestLimits maxAllowedContentLength="115343360" /></requestFiltering></security>
    <httpErrors existingResponse="PassThrough" />
  </system.webServer>
</configuration>
"@
[IO.File]::WriteAllText("$root\web.config", $xml, (New-Object Text.UTF8Encoding($false)))
$ap = 'MACHINE/WEBROOT/APPHOST'
Set-WebConfigurationProperty -PSPath $ap -Filter 'system.webServer/proxy' -Name enabled -Value $true
Set-WebConfigurationProperty -PSPath $ap -Filter 'system.webServer/proxy' -Name preserveHostHeader -Value $true
Set-WebConfigurationProperty -PSPath $ap -Filter 'system.webServer/proxy' -Name includePortInXForwardedFor -Value $false
Set-WebConfigurationProperty -PSPath $ap -Filter 'system.webServer/proxy' -Name timeout -Value ([TimeSpan]'00:03:00')
if (Get-Website -Name $SiteName) { Remove-Website -Name $SiteName }
New-Website -Name $SiteName -PhysicalPath $root -Port 80 -HostHeader $HostName | Out-Null
New-WebBinding -Name $SiteName -Protocol https -Port 443 -HostHeader $HostName -SslFlags 1
(Get-WebBinding -Name $SiteName -Protocol https).AddSslCertificate($CertThumbprint, 'My')
Start-Website -Name $SiteName

$envFile = "$InstallDir\.env"
if (Test-Path $envFile) {
    $t = [IO.File]::ReadAllText($envFile)
    if ($t -match 'IDSS_COOKIE_SECURE=false') {
        [IO.File]::WriteAllText($envFile, ($t -replace 'IDSS_COOKIE_SECURE=false', 'IDSS_COOKIE_SECURE=true'), (New-Object Text.UTF8Encoding($false)))
        Restart-Service 'IrrigationDSS-Web'
        Wait-Healthy $Port
    }
}
Write-Host "IIS serves https://$HostName" -ForegroundColor Green
