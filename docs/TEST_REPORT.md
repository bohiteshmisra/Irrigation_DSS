# Test report, version 1.0.0

29 December 2026. All results use synthetic data. This is not a security audit or user acceptance test.

## Windows Server 2022

GitHub Actions runs `.github/workflows/windows.yml` on a clean Windows Server 2022 machine with PostgreSQL 14 and PostGIS 3.6. All steps passed:

| Step | Result |
|---|---|
| Automated tests | 82 passed |
| Offline package built, then installed from the zip with `install.ps1` | Passed. Both services run as LocalService |
| Portal used over HTTP: sign-in, jurisdiction, demand, roster, six reports, maps, telemetry | Passed |
| The same through IIS with HTTPS | Passed |
| Backup, deletion of all gauge readings, restore | Passed: 16,395 readings before and after, in about 20 seconds |
| Update with automatic backup, then uninstall | Passed |

## Acceptance criteria of the master prompt

| Phase | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Clean Windows machine runs the portal; access tests pass | Pass | Windows run; `test_every_api_route_needs_sign_in`, `test_role_limits`, `test_division_sees_only_its_canals` |
| 2 | Pilot canal imports; trace and water table map correct | Pass on synthetic canal | `test_trace`, `test_spatial_formats`, `test_kriging_honours_wells_and_masks` |
| 3 | Parcels link; mismatches queue; owner masking proven | Pass on synthetic parcels | `test_parcel_import_bigha_aadhaar_and_links`, `test_area_mismatch_queue`, `test_owner_masking_reveal_and_audit` |
| 4 | Requirement test case matches; crop map reports accuracy | Pass | `test_master_prompt_water_requirement_case`: 46, 36, 80 mm; 800 m³/ha; 32.7 cusec |
| 5 | Simulator runs; roster respects constraints; exports | Pass | `test_roster_respects_all_constraints`, `test_roadmap_scenario_and_exports` |
| 6 | KPIs match hand calculation; assistant refuses outside jurisdiction | Pass for the KPIs sampled: tail feeding, conveyance, physical and financial progress | `test_kpis_match_hand_calculation`, `test_assistant_respects_jurisdiction` |
| 7 | UAT signed off; backup restored | Restore passed; UAT not done | Windows run |

Reference checks: ETo against FAO-56 examples 8, 18 and 20.

## Models, on synthetic data

These figures show that the method works. They say nothing about accuracy on real fields.

| Use | Model | Baseline | Outcome |
|---|---|---|---|
| Crop classification, macro F1 | 0.90 | 0.63, last season's map | Candidate |
| 10-day supply, MAE | 0.16 cumec | 0.22 cumec, same period last year | Candidate |
| Water table, RMSE | 0.24 m | 0.29 m, last year's value | Candidate |
| Flow anomaly, F1 | 0.62 | 0.63, fixed thresholds | Rejected; thresholds stay in use |

## Load

Measured on a 2-core Linux machine that also ran the database and the test clients. Each user reloaded the landing page and six map tiles about every 10 seconds.

| Users | Landing page data, 95th percentile | Map tile, 95th percentile | Errors |
|---|---|---|---|
| 50 | 0.11 s | 0.06 s | 0 |
| 200 | 3.1 s | 2.2 s | 0 |

The targets are 3 seconds and 1 second for 200 users. They were **not met on this small machine**. Repeat the test on the production server before go-live.

## Browser

All screens were opened in Chrome at 1366 × 768 without script errors, and selected screens at 390 × 844 and in Hindi. Calculating demand, proposing and approving a roster, revealing a name, tracing a canal and sending an inspection recorded offline were run through the interface. Edge and Firefox were not tested.

## Not tested

State-scale volumes, real department files, a real SCADA historian, screen readers, and penetration testing.
