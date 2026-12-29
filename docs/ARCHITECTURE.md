# Architecture

```
Browser ── HTTPS ── IIS (reverse proxy) ── FastAPI web service (several processes)
                                                   │
SCADA historian ── read-only ── Worker service ── PostgreSQL + PostGIS
Approved APIs ─────────────────────┘
```

| Part | Location | Notes |
|---|---|---|
| Web interface | `frontend/` | React, TypeScript, MapLibre GL, ECharts, i18next. A service worker keeps the field form usable offline |
| API | `backend/app/api/` | One file per module. Every endpoint checks role and jurisdiction |
| Calculations | `backend/app/engine/` | Pure functions without database access, so they can be tested alone |
| Models and forecasts | `backend/app/ml.py`, `forecast.py` | Each trainer returns its result beside the baseline |
| Imports, connectors | `backend/app/importing.py`, `connectors.py` | Connectors feed the same checks as a file upload |
| Jobs | `backend/app/worker.py` | Queue in the `job` table, claimed with `FOR UPDATE SKIP LOCKED` |
| Windows scripts | `deploy/windows/` | PowerShell 5.1, WinSW as service wrapper |

## Main rules in the code

- **Jurisdiction.** Each irrigation unit has a path such as `/1/4/9/`. A user sees rows whose unit path starts with their own. Records outside it answer 404, the same as records that do not exist. Map tiles use the same rule.
- **Water balance.** The demand run stores the need at the outlet and at the source. The optimiser starts from the outlet figure and adds canal losses reach by reach, so losses are not counted twice.
- **Roster optimiser.** A mixed-integer programme solved by HiGHS through SciPy. It minimises unmet demand weighted by crop stage. Limits: supply, reach capacity, minimum running flow, minimum turn length, minimum source flow and fairness. Fairness holds for every canal, so the last tail canal cannot be sacrificed for a good average. If no plan is possible, each limit is dropped in turn to name the cause.
- **Telemetry.** Monthly partitions. Raw rows are insert-only by database trigger, and the quality flag is written once with the row.
- **Reproducibility.** Demand runs, plans and scenarios store their inputs and parameters.
- **No control path.** The OPC UA connector only reads values. A test fails if a write call appears in the code.

## Choices that differ from the master prompt

| Prompt | Used | Reason |
|---|---|---|
| LightGBM, statsmodels | scikit-learn, own Mann-Kendall and Sen's slope | Fewer binary packages; the tests cover the formulas |
| GeoPandas, Rasterio | pyogrio, Shapely, pyproj | Raster processing is not built yet |
| GeoServer | Not included | Needs Java and its own hardening. Maps use tiles from PostGIS directly |
| HiGHS / OR-Tools | HiGHS inside SciPy | No extra dependency |

Versions are pinned in `backend/requirements.txt` and `frontend/package-lock.json`.
