# UP Irrigation Decision Support System

A web portal for the Irrigation and Water Resources Department, Uttar Pradesh. It runs natively on Windows Server, without Docker or WSL, and works in Hindi and English.

![Overview screen with synthetic data](docs/screenshots/overview.png)

It helps officers answer five questions: is water reaching the tail, where the water table is falling, how much water each outlet needs, how to share limited supply, and where to install SCADA first.

**The included data is synthetic.** Every record, screen, chart and export made from it carries a "Demo data" label. The portal is read-only towards the field: it never sends a command to a gate or pump.

## Install on Windows

1. Install [Python 3.12 (64-bit)](https://www.python.org/downloads/windows/) for all users, and [PostgreSQL](https://www.postgresql.org/download/windows/) 14 or later with the PostGIS bundle from StackBuilder.
2. Get the installation package `Irrigation_DSS-<version>-windows-x64.zip` and extract it. It is attached to each [release](../../releases), and to each successful run under [Actions](../../actions) as `windows-package`. A clone of this repository also works if the server has internet access and Node.js 22.
3. In PowerShell, opened as administrator, in the extracted folder:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\deploy\windows\install.ps1 -WithDemoData
   ```

4. Open http://localhost:8080. Demo user names and their password are in `C:\IrrigationDSS\demo-users.txt`.

The package itself needs no internet access on the server. For HTTPS through IIS, updates, backup and restore, see the [Windows deployment guide](docs/INSTALL_WINDOWS.md).

## Documents

| Document | Purpose |
|---|---|
| [Windows deployment guide](docs/INSTALL_WINDOWS.md) | Install, HTTPS, update, backup, restore, faults |
| [User manual](docs/USER_MANUAL_EN.md) · [उपयोगकर्ता पुस्तिका](docs/USER_MANUAL_HI.md) | Day-to-day use by role |
| [Requirements and status](docs/SRS.md) | Each requirement of the master prompt: met, partly met or not met |
| [Architecture](docs/ARCHITECTURE.md) · [Data dictionary](docs/DATA_DICTIONARY.md) · [API](docs/openapi.json) | For developers |
| [Security and privacy](docs/SECURITY.md) | Controls, and items needing legal or departmental confirmation |
| [Test report](docs/TEST_REPORT.md) | What was tested, results and limits |
| [Assumptions](docs/ASSUMPTIONS.md) · [Backlog](docs/BACKLOG.md) | Choices made, and what is not built |

## Develop

Needs Python 3.12, Node.js 22 and PostgreSQL with PostGIS.

```powershell
cd backend
python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt
$env:IDSS_DATABASE_URL = "postgresql+psycopg://idss:<password>@127.0.0.1:5432/idss"
$env:IDSS_SECRET_KEY = .venv\Scripts\python -m app.manage generate-key
$env:IDSS_COOKIE_SECURE = "false"
.venv\Scripts\python -m app.manage migrate
.venv\Scripts\python -m app.manage seed
.venv\Scripts\python -m app.manage load-demo
.venv\Scripts\python -m uvicorn app.main:app --port 8080 --reload
# second window
cd frontend; npm ci; npm run dev
```

Tests use a separate database whose name must end in `_test`: set `IDSS_TEST_DATABASE_URL`, then run `python -m pytest`. Each push to `main` runs the tests, a full installation, IIS publishing, backup, restore and update on Windows Server 2022. Creating a release with a tag such as `v1.0.0` on the Releases page attaches the installation package to it.
