# Requirements and status

Status of each requirement in `UP_Irrigation_DSS_Master_Prompt.md` for version 1.0.0. "Met" means built and tested on synthetic data, not accepted by the department.

| Section | Requirement | Status | Where, or what is missing |
|---|---|---|---|
| 2 | Synthetic flag and visible demo label | Met | `is_synthetic`, banner, chart and export labels |
| 2 | No idle buttons, backlog and assumptions recorded | Met | `docs/` |
| 2, 12 | Stop for approval after each phase | Not followed | Phases 1 to 6 were built together, as asked for a deployable version |
| 3 | Nine roles with jurisdiction, two hierarchies and mapping | Met | `security.py`, `admin_unit`, `irrigation_unit`, `unit_admin_map` |
| 4A | Canal import in six formats with checks before saving | Met | `importing.py` |
| 4A | Directed network, tracing, reach details, structures, status colours | Met | `engine/network.py`, Canals screen |
| 4A | Offline inspection with GPS photo | Met | Field inspection screen |
| 4A | Wells, kriging with IDW fallback, error, mask, trends, official category, conjunctive use | Met | `engine/kriging.py`, `engine/trends.py`, `api/water.py`. Well telemetry is not connected |
| 4B | Parcel linking, variance queue, area units, Kruti Dev, disclaimer, masking | Met | `api/land.py`, `engine/hindi.py` |
| 4B | Authorised API mode | Partly | General REST connector; no source is connected |
| 4B | Partition, mutation, joint holdings, history | Partly | Partition by API, shares and dates by import; no mutation screen |
| 4C | Crop survey, field verification, mismatches | Met | Field photo is not stored for crop checks |
| 4C | Classification from Sentinel-1/2 | Partly | Trains on index values imported per parcel; no image processing |
| 4C | Water requirement with roll-up and visible inputs | Met | `engine/demand.py`. The test case gives 46, 36 and 80 mm, 32.7 cusec |
| 4D1 | Scoring, stages, BOQ, cost, savings range, comparison, Word and Excel | Met | `engine/roadmap.py` |
| 4D2 | OPC UA, MQTT, CSV/REST, simulator, quality flags, raw data kept | Partly | MQTT is not built |
| 4D2 | No commands to field equipment | Met | Read-only code and a test |
| 4D3 | Optimiser, fairness, infeasibility reason, comparison, approval | Met | `engine/allocation.py` |
| 4E | Assets, work orders, maintenance dates, downtime, rule-based alerts | Met | `api/assets.py` |
| 4F | KPIs with definitions, evaluation, reports in PDF, Excel and Word, both languages | Met | `kpis.py`, `reports/docs.py`. Water productivity needs yield data |
| 4G | Alerts with owner, severity, escalation, closure | Met | `alerting.py` |
| 4G | Hindi/English assistant within jurisdiction | Met | Approved queries on six subjects; no language model |
| 5 | Models tested against baselines, register, approval | Met | `ml.py`. Anomaly detection is tested on simulated faults only |
| 6 | Connector configuration, retry, schedule, provenance, health, manual fallback | Met | `connectors.py` |
| 7 | Native Windows, no Docker, database queue, IIS | Met | GeoServer is not included; see `ARCHITECTURE.md` |
| 8 | Data model | Met | `DATA_DICTIONARY.md` |
| 9 | Landing page, two languages, small screens, status without colour alone | Met | |
| 9 | WCAG 2.1 AA and GIGW | Partly | Keyboard use, labels and contrast were designed in; no formal audit |
| 10 | Security controls | Partly | SSO is not built; external audit pending. See `SECURITY.md` |
| 11 | Performance at 200 users | Partly | See `TEST_REPORT.md`. State scale is untested |
| 11 | Daily backup and tested restore | Met | Restore is tested on every push. RTO on real volume is not measured |
| 12 | Phase 7: UAT, training, security test | Not met | Needs the department |
