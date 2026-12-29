# Master Development Prompt: AI-Based Irrigation Decision Support System (UP Irrigation DSS)

**How to use:** Fill in section 0, put this file in the root of an empty repository, and give your AI coding tool the kick-off prompt in section 14. Build one phase at a time.

---

## 0. Project settings (edit before use)

| Setting | Value |
|---|---|
| Client | Irrigation and Water Resources Department, Government of Uttar Pradesh |
| Wing | M&E, read here as **Monitoring & Evaluation**. If it means Mechanical & Electrical, build Module E straight after Module A and make it the default landing page |
| Pilot area | [one canal command, e.g. a branch canal with its distributaries and minors] |
| Repository | [GitHub owner/repo] |
| Server | Windows Server 2022, on-premises or State Data Centre, IIS |
| Languages | Hindi and English |
| AI model for the assistant | [on-premises model / approved cloud API / disabled] |
| Existing code to reuse | [optional: India_GIS boundary layers, Agri_DSS crop modules] |

---

## 1. Role and objective

You are a senior solution architect and full-stack engineer with experience in irrigation engineering, GIS, SCADA and machine learning. Build a working, deployable web portal that runs on Windows and helps the department answer these questions:

1. What is the condition and actual reach of each canal, and is water getting to the tail?
2. Where is the water table falling, stable or waterlogged?
3. Which land parcels and crops lie in each outlet command, and how much water do they need this week?
4. Given limited supply, how should water be allocated and rostered between canals?
5. Where should SCADA be installed first, in what sequence, at what cost and with what benefit?

Every screen must support one of these decisions. Do not add decorative screens.

## 2. Working rules

- Build in the phases of section 12. At the end of each phase, run the tests, list what works and what does not, then stop for my approval.
- Do not invent department data, API endpoints, credentials, costs or statistics. Where real data is missing, use synthetic data, store it with `is_synthetic = true`, and show a visible "Demo data" label on every screen, chart and export that uses it.
- Do not scrape government portals or bypass logins or CAPTCHAs. Use authorised APIs or official file exports only.
- Never leave a button, menu or chart that does nothing. If a feature is not built, leave it out and list it in `docs/BACKLOG.md`.
- Use a neutral placeholder logo. Government emblems are added by the client after approval.
- Record assumptions in `docs/ASSUMPTIONS.md`. Ask me only when a wrong assumption would force a rebuild.

## 3. Users and access

Access is limited by role **and** by jurisdiction. A user sees only their own unit and those below it.

| Role | Main use |
|---|---|
| Engineer-in-Chief / Secretariat | State summary, exceptions, approvals (read-only) |
| Chief Engineer / Superintending Engineer | Zone or circle comparison, allocation approval |
| Executive Engineer (Division) | Rosters, demand and supply, field issues |
| Assistant / Junior Engineer | Gauge readings, canal inspection, asset updates |
| Field revenue and crop staff | Crop verification, irrigated area recording |
| M&E analyst | KPIs, evaluation, reports, data quality |
| SCADA / control room operator | Telemetry and alarm view |
| Water User Association (optional) | Own outlet roster and grievances |
| System administrator | Users, master data, connectors, audit |

Maintain two separate hierarchies and the mapping between them:

- **Administrative:** State > District > Tehsil > Block > Gram Panchayat > Village, using LGD codes
- **Irrigation:** Zone > Circle > Division > Sub-division > Section, and Main canal > Branch > Distributary > Minor > Outlet (kulaba)

## 4. Functional modules

### Module A: Canal network and water table mapping

**Canals**
- Import canal alignments from Shapefile, GeoPackage, KML, GeoJSON, DXF and CSV. Validate geometry, CRS, chainage and connectivity, and show an error report before saving.
- Store the network as a connected, directed graph from headworks to outlet, so that upstream and downstream tracing works.
- Record for each reach: chainage, design discharge, bed width, full supply depth, slope, lining, culturable command area (CCA), condition and last desilting date.
- Map structures: headworks, regulators, falls, escapes, outlets, gauges, pump canals and state tube wells.
- Colour reaches by status: design against actual discharge, tail-fed or not, breach, silted, closed.
- Mobile-friendly form for inspections with GPS photo, usable offline with later sync.

**Water table**
- Store observation wells and piezometers with depth to water level in metres below ground level (m bgl), pre-monsoon and post-monsoon readings, and telemetry where available.
- Produce interpolated depth and change maps (kriging, with IDW as fallback). Show well locations and cross-validation error, and mask areas with too few wells.
- Show the official block category (safe, semi-critical, critical, over-exploited, saline) from the uploaded assessment. Do not calculate a substitute category.
- Flag waterlogging risk and falling trends (Mann-Kendall test with Sen's slope) using configurable thresholds.
- Conjunctive use view: identify where canal supply should replace groundwater pumping, and where the reverse applies.

### Module B: Land registry integration

- Link each parcel by ULPIN where available, otherwise by village code + gata/khasra number. Keep the khatauni reference and date.
- Sources: UP Bhulekh (record of rights), UP Bhu Naksha (cadastral maps) and the AgriStack Farmer Registry. Build each as a connector with two modes: **authorised API** and **bulk file import**. File import must be complete, as API approval may take time.
- Overlay parcels on outlet commands and calculate the parcel area within each command, the outlet and the responsible section.
- Handle area differences between record and map: store both, show the variance, and send cases above a configurable tolerance to a review queue.
- Handle Hindi text, including conversion of legacy fonts such as Kruti Dev to Unicode, and name transliteration for search.
- Store area in hectares. Convert bigha/biswa using a **district-wise configurable table**, because the local bigha differs.
- Handle partition, mutation, joint holdings and history with effective dates.
- The portal is not a legal record of title. Print this statement on every parcel view and export.
- Mask owner names, father's names and contact details by default. Reveal only to authorised roles, with purpose recorded in the audit log. Do not store Aadhaar numbers.

### Module C: GIS-based crop survey and water requirement

**Crop survey**
- Import the Digital Crop Survey / Crop Sown Registry by season (Kharif, Rabi, Zaid) and support field verification with GPS and photo.
- Classify crops from Sentinel-2 (NDVI, NDWI, time series) and Sentinel-1 for cloudy Kharif periods. Start with a Random Forest or gradient boosting baseline.
- Split training and test data by location, not at random. Publish the confusion matrix, F1 score by crop and map confidence. Do not display low-confidence parcels as confirmed.
- Show mismatches between survey, satellite and irrigated-area records for field checking.

**Water requirement**
- Reference evapotranspiration (ETo) by FAO-56 Penman-Monteith; use Hargreaves only when inputs are missing, and label it.
- `ETc = Kc × ETo`, with Kc by crop, stage and sowing date from an editable table.
- `Net irrigation requirement = ETc − effective rainfall − change in available soil moisture − shallow groundwater contribution`, with a floor of zero. For paddy, add nursery, puddling and percolation needs.
- `Gross requirement = Net requirement ÷ overall efficiency (conveyance × distribution × field application)`.
- Roll up from parcel to outlet, minor, distributary, branch and division, in mm, m³ and cusec. Show 10-day and seasonal values, with the inputs visible for each result.

*Unit test the calculation with this case:* ETo 4.0 mm/day, Kc 1.15, 10 days, effective rainfall 10 mm, no soil moisture or groundwater contribution, overall efficiency 0.45. Expected: ETc 46 mm, net 36 mm, gross 80 mm, or 800 m³/ha. For 1,000 ha this is 80,000 m³/day, about 32.7 cusec.

### Module D: SCADA roadmap and optimum water use

**D1. Roadmap planner**
- Score each candidate site (headworks, cross regulator, distributary head, tail, pump house, tube well) using editable weights: discharge controlled, CCA served, supply-demand gap, tail shortage, losses, structure condition, power and network availability, access and security.
- Group sites into four stages:

| Stage | Scope | Move to next stage when |
|---|---|---|
| 0. Baseline | Asset survey, gauge calibration, rating curves, network survey | Data for pilot canal is verified |
| 1. Monitor | Level, flow and gate-position sensors, RTUs, telemetry, control room view | Data availability and accuracy targets are met for one season |
| 2. Supervise | Motorised gates, operator-controlled remote operation within the SCADA system | Safety, manual override and operator training are proven |
| 3. Optimise | DSS recommends gate schedules; operator approves each one | Benefits are independently evaluated |

- For each stage, generate a site list, bill of quantities, cost estimate from a **user-entered** rate table, O&M cost, expected water saving as a range, dependencies, risks and timeline. Export to Word and Excel for DPR use.
- Compare scenarios, for example "20 sites in year 1" against "50 sites over 3 years", with benefit-cost ratio and sensitivity.

**D2. Telemetry layer**
- Read-only connectors for OPC UA, MQTT and CSV/REST from SCADA historians. Leave Modbus and DNP3 to the RTU or SCADA gateway.
- Include a simulator that produces realistic flow, level and gate data, faults and gaps, so the system can be shown before hardware exists.
- Check each reading for range, spikes, flat-lining, missing data and timestamp errors. Store a quality flag. Never overwrite raw data.
- **The portal must never send commands to gates or pumps.** Control stays in the SCADA system behind a segregated network zone, with local manual override. Follow IEC 62443 principles.

**D3. Allocation optimiser**
- Inputs: forecast supply, demand from Module C, canal capacity, losses, minimum flow, current roster and groundwater status.
- Method: linear or mixed-integer programming (HiGHS or OR-Tools). Minimise unmet demand weighted by crop stage, with an explicit fairness constraint between head and tail reaches.
- Output: a proposed 10-day or weekly roster (osrabandi) showing discharge, days open, unmet demand and binding constraints. If no solution is feasible, explain which constraint causes it.
- Compare with the current roster. An authorised officer must approve, edit or reject each plan, giving a reason.

### Module E: Assets and maintenance

- Register gates, pumps, motors, transformers, tube wells and sensors, with status, running hours, breakdowns and energy use.
- Work orders, preventive maintenance calendar, downtime and command area affected by each failure.
- Predict failure only after sufficient history exists; until then use rule-based alerts.

### Module F: Monitoring, evaluation and reporting

Every KPI needs a stated formula, unit, data source, frequency, owner, baseline and target. Include at least:

- Tail-feeding percentage (tails receiving design supply ÷ total tails)
- Irrigation potential created against potential utilised
- Supply against demand ratio, by canal and 10-day period
- Conveyance efficiency (outflow ÷ inflow, by reach)
- Head-to-tail equity ratio
- Roster compliance
- Water productivity (kg/m³) where yield data exists
- Change in water table, by block and season
- Asset availability and mean time to repair
- Physical and financial progress of works
- Data completeness and timeliness, by division

Provide before/after and with/without comparisons for evaluation, and one-click monthly, seasonal and division review reports in PDF, Excel and Word, in Hindi and English.

### Module G: Alerts and AI assistant

- Alerts for tail shortage, abnormal losses, possible breach, waterlogging, falling water table, sensor failure and overdue data. Each has an owner, severity, escalation time and closure note.
- A Hindi/English question assistant, for example "Which minors in my division had no tail supply last week?" It must use approved read-only queries, respect the user's role and jurisdiction, show the source records and date, and say when data is not available. It must not generate figures itself.
- Keep the assistant switchable. All other modules must work without it and without internet access to a language model.

## 5. AI requirements

| Use | Baseline to beat | Report |
|---|---|---|
| Crop classification | Last season's crop map | F1 by crop, confusion matrix |
| Supply and demand forecast (10-day) | Same period last year | MAE, prediction interval |
| Water table forecast (seasonal) | Seasonal naive | RMSE by block, prediction interval |
| Flow anomaly detection | Fixed thresholds | Precision, recall, false alarms per week |

Do not deploy a model that fails to beat its baseline; use the baseline and say so. Maintain a model register with version, training period, metrics and approver. Show confidence and main drivers with each recommendation. Officers make the decisions.

## 6. Data sources and connectors

| Data | Likely source | First delivery method |
|---|---|---|
| Canals, structures, discharge | Department records and surveys | File import, manual entry |
| Groundwater | CGWB / India-WRIS (WIMS), UP Ground Water Department | File import, then approved API |
| Land records and maps | UP Bhulekh, UP Bhu Naksha | Official export, then approved API |
| Farmers and crops | AgriStack Farmer Registry, Digital Crop Survey | Official export, then approved API |
| Weather and rainfall | IMD; openly licensed gridded data as fallback | Import, then approved API |
| Satellite imagery | Sentinel-1 and 2, Landsat; Bhuvan/NRSC layers | Open catalogue, cached locally |
| Boundaries | LGD codes, Survey of India | File import |
| Real-time flow | SCADA historian or simulator | Simulator, then OPC UA / MQTT |

Confirm current access terms before writing each connector. Each connector needs configuration, retry, schedule, validation, provenance (source, date, version), a health indicator and a manual upload fallback. Failure of one source must not stop the portal.

## 7. Technology (must run natively on Windows, without Docker or WSL)

- **Frontend:** React, TypeScript, MapLibre GL, ECharts, i18next
- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, Pydantic
- **Database:** PostgreSQL with PostGIS; native date partitioning for telemetry
- **Maps:** vector tiles from PostGIS (`ST_AsMVT`); GeoServer for WMS/WFS sharing
- **Analytics:** GeoPandas, Rasterio, scikit-learn, LightGBM, statsmodels, HiGHS / OR-Tools
- **Jobs:** a database-backed queue running as a Windows service. Do not depend on Celery or Redis, as they lack official Windows support
- **Hosting:** IIS as HTTPS reverse proxy, backend as a Windows service

Pin compatible, currently supported versions and record them. If a component does not run on Windows, propose an alternative before continuing. Store geometry in EPSG:4326, and calculate area and length in the correct UTM zone (43N or 44N for UP) or as geodesic values.

## 8. Core data model

Design and document tables for: administrative units, irrigation units, canal reach, network node, structure, outlet command, gauge reading, observation well, water level, parcel, parcel history, landholder (restricted), crop survey, crop coefficient, weather, demand run, allocation plan, roster, SCADA site, telemetry, asset, work order, KPI definition, KPI value, alert, model version, data source, user, jurisdiction and audit log.

Every record carries source, timestamp, quality status and `is_synthetic`. Every calculation run stores its inputs and parameters so that results can be reproduced.

## 9. User interface

- Landing page: map in the centre, exceptions needing action on one side, and no more than six KPIs above. Allow drill-down from state to outlet.
- Plain, professional government style, readable on a 1366 × 768 office screen and on a mobile phone.
- Hindi and English switch across labels, alerts and reports. Use Unicode Devanagari fonts that also render in PDFs.
- Every map has a legend, date, source and layer control. Do not use colour alone to show status.
- Meet WCAG 2.1 AA and GIGW requirements. Handle empty, loading and error states.

## 10. Security, privacy and compliance

- Role and jurisdiction checks enforced on the server, not only in the interface. MFA for privileged users. SSO-ready.
- Encryption in transit and at rest, secrets outside the repository, session limits, rate limits and OWASP Top 10 protection.
- Tamper-evident audit log for personal data access, approvals, edits and exports.
- Design to support the Digital Personal Data Protection Act 2023, CERT-In directions and applicable national geospatial data guidelines. List items needing legal or departmental confirmation.
- Prepare for a security audit by a CERT-In empanelled auditor before go-live.

## 11. Performance targets

- Pilot: one canal command. Design for state scale: a canal network of over 75,000 km and several crore parcels.
- Dashboard under 3 seconds and map tiles under 1 second at the 95th percentile on pilot data, for 200 concurrent users.
- Daily backup, tested restore, RPO 24 hours and RTO 8 hours. State-scale figures must be tested, not assumed.

## 12. Build phases and acceptance

| Phase | Build | Accept when |
|---|---|---|
| 1 | Architecture, data model, login, roles, jurisdictions, Windows installer | Clean Windows machine runs the portal from the install guide; access tests pass |
| 2 | Module A | Pilot canal imports; upstream/downstream trace and water table map are correct |
| 3 | Module B | Parcels link to outlets; mismatches enter the review queue; owner masking is proven |
| 4 | Module C | Water requirement test case matches; crop map reports its accuracy |
| 5 | Module D | Simulator runs; roster respects all constraints; roadmap exports to Word and Excel |
| 6 | Modules E, F, G | KPIs match hand-calculated samples; assistant refuses data outside jurisdiction |
| 7 | Hardening, load test, security test, UAT, training | UAT signed off; backup is restored successfully |

## 13. Deliverables

Source code; PowerShell scripts `install.ps1`, `update.ps1`, `backup.ps1` and `restore.ps1`; database migrations; synthetic pilot dataset; automated tests; OpenAPI documentation; SRS, architecture and data dictionary; Windows deployment guide; user manual in Hindi and English; test and security report.

**Out of scope unless approved:** direct gate or pump control, water-charge billing, legal title decisions, and automatic publishing of rosters.

---

## 14. Prompts to run

**Kick-off**
> Read `UP_Irrigation_DSS_Master_Prompt.md` fully. Do not write application code yet. Give me: (1) your understanding in 10 lines, (2) up to 8 questions that would change the design, (3) architecture and folder structure, (4) database schema, (5) the main risks and data dependencies, and (6) a task list for Phase 1. Wait for my approval.

**For each phase**
> Build Phase [N] only, following the master prompt. Write tests first for calculations and access control. Run everything on Windows, fix failures, update the documentation, then report the acceptance criteria as pass or fail with evidence. Stop there.

**Review before go-live**
> Act as an independent reviewer. Check the code against the master prompt. List every requirement as met, partly met or not met, with file references. Look specifically for placeholder buttons, invented data without a demo label, missing server-side access checks, unit conversion errors, and any path by which the portal could send a command to field equipment. Do not fix anything yet.