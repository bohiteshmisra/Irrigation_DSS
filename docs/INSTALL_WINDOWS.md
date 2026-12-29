# Windows deployment guide

Tested on Windows Server 2022. Windows 10 and 11 (64-bit) use the same steps.

## 1. Prepare the server

| Item | Pilot size |
|---|---|
| Processor, memory, disk | 4 cores, 16 GB, 100 GB SSD. For 200 users working at once, plan 8 cores and test |
| Python | 3.12, 64-bit, **installed for all users** |
| PostgreSQL | 14 or later, with the PostGIS bundle (StackBuilder > Spatial Extensions) |
| IIS modules (only for HTTPS) | [URL Rewrite](https://www.iis.net/downloads/microsoft/url-rewrite) and [Application Request Routing](https://www.iis.net/downloads/microsoft/application-request-routing) |

Turn on BitLocker for the drives that hold PostgreSQL and `C:\IrrigationDSS`. This is the encryption at rest.

## 2. Install

Extract the release package, open PowerShell as administrator in that folder and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\deploy\windows\install.ps1 -WithDemoData
```

Leave out `-WithDemoData` for a real installation. Demo data can only be loaded into an empty system, so keep the demonstration and the real portal in separate installations.

The script asks for the PostgreSQL superuser password and a password for the portal administrator. It then creates:

- the database and a login of its own without superuser rights
- `C:\IrrigationDSS` with the program, settings (`.env`), photos, logs and backups
- the services **IrrigationDSS Web** and **IrrigationDSS Worker**, running as LocalService and starting with Windows
- a backup task at 01:30 every night

Useful options: `-InstallDir`, `-Port`, `-Workers`, `-PgBin`, `-PythonExe`, `-DbName`, `-AdminUser`, `-RequireMfa`.

## 3. HTTPS through IIS

The portal listens only on the server itself until this step. Import the certificate into *Local Computer > Personal*, then:

```powershell
.\deploy\windows\configure-iis.ps1 -HostName dss.example.gov.in -CertThumbprint <thumbprint>
```

HTTP requests are redirected to HTTPS. Open ports 80 and 443 in the firewall, and keep 8080 closed.

## 4. First set-up of a real installation

1. Sign in as the administrator and set up MFA.
2. In **Data imports**, load in this order: admin units, irrigation units, unit map, area units, canals, outlets, structures, parcels, landholders. Each data type has a template.
3. Load weather, wells, water levels, block assessment, gauges and crop survey.
4. In **Administration**, create users at the right unit and check the thresholds.
5. In **KPIs and reports**, enter baselines and targets. In **SCADA > Rate table**, enter approved rates.

A file is checked first and saved only when it has no errors.

## 5. Update, back up, restore

```powershell
# from the folder of the new package; takes a backup first and goes back if the update fails
.\deploy\windows\update.ps1

# extra backup, for example to another drive
C:\IrrigationDSS\app\deploy\windows\backup.ps1 -Destination E:\dss-backups

# restore; the present database is kept under another name
C:\IrrigationDSS\app\deploy\windows\restore.ps1 -BackupDir C:\IrrigationDSS\backups\dss_20261229_013000
```

Backups hold the encryption key and personal data. Copy them to a second, access-controlled place every day. Restore one on a test server each quarter and note how long it takes.

## 6. Settings

Edit `C:\IrrigationDSS\.env`, then run `Restart-Service IrrigationDSS-Web, IrrigationDSS-Worker`.

| Setting | Meaning |
|---|---|
| `IDSS_REQUIRE_MFA` | MFA for privileged roles. The demo installation sets `false`; use `true` for real data |
| `IDSS_ASSISTANT_ENABLED` | Switches the question assistant on or off |
| `IDSS_BASEMAP_URL` | Approved raster map background. Empty means none |
| `IDSS_SESSION_IDLE_MINUTES`, `IDSS_SESSION_MAX_HOURS` | Session limits, 30 minutes and 12 hours by default |
| `IDSS_DB_POOL_SIZE` | Database connections per web process. Processes × this must stay below PostgreSQL `max_connections` |

API secrets for connectors go in the service environment: add `<env name="NAME" value="..."/>` to `C:\IrrigationDSS\services\IrrigationDSS-Worker.xml` and give `NAME` as `secret_env` in the source settings.

## 7. If something goes wrong

| Sign | Do this |
|---|---|
| The page does not open | `Get-Service IrrigationDSS*`, then read `C:\IrrigationDSS\logs\IrrigationDSS-Web.err.log` |
| "Something went wrong. Quote reference …" | Search the same log for the reference |
| Alerts or telemetry do not change | Check the Worker service and **Administration > Jobs** |
| "Python is installed for one user only" | Reinstall Python 3.12 with *Install for all users* |
| Port 8080 is in use | Install with `-Port 8090` |
| An administrator lost the MFA device | Another administrator uses **Reset MFA**. Keep two administrators |

`uninstall.ps1` removes the services, IIS site and backup task. It keeps the files and the database.
