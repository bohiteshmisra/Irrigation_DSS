# Data dictionary

Generated from `backend/app/models.py`. Do not edit by hand.

Tables marked **P** also carry `source`, `recorded_at`, `quality_status` and `is_synthetic`.
Geometry is stored in EPSG:4326. Areas are geodesic, in hectares. Discharge is in cumec.

## admin_unit (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| level | VARCHAR(20) | no |  |
| lgd_code | VARCHAR(30) | no |  |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| parent_id | INTEGER | yes | → admin_unit.id |
| geom | MULTIPOLYGON | yes |  |

## alert (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| rule_code | VARCHAR(30) | no | → alert_rule.code |
| dedup_key | VARCHAR(120) | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| reach_id | INTEGER | yes | → canal_reach.id |
| severity | VARCHAR(10) | no |  |
| owner_role | VARCHAR(30) | no |  |
| text_en | TEXT | no |  |
| text_hi | TEXT | no |  |
| evidence | JSONB | no |  |
| raised_at | DATETIME | no |  |
| escalate_at | DATETIME | no |  |
| status | VARCHAR(20) | no |  |
| closure_note | TEXT | yes |  |
| closed_by | TEXT | yes |  |

## alert_rule (P)

| Column | Type | Null | Key |
|---|---|---|---|
| code | VARCHAR(30) | no | PK |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| params | JSONB | no |  |
| severity | VARCHAR(10) | no |  |
| owner_role | VARCHAR(30) | no |  |
| escalate_hours | INTEGER | no |  |
| enabled | BOOLEAN | no |  |

## allocation_plan (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| demand_run_id | INTEGER | no | → demand_run.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| params | JSONB | no |  |
| result | JSONB | no |  |
| status | VARCHAR(20) | no |  |
| created_by | TEXT | no |  |
| decided_by | TEXT | yes |  |
| decided_at | DATETIME | yes |  |
| decision_reason | TEXT | yes |  |

## app_user

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| username | VARCHAR(80) | no |  |
| full_name | TEXT | no |  |
| role | VARCHAR(30) | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| outlet_id | INTEGER | yes | → outlet.id |
| password_hash | TEXT | no |  |
| totp_secret | TEXT | yes |  |
| mfa_enabled | BOOLEAN | no |  |
| active | BOOLEAN | no |  |
| must_change_password | BOOLEAN | no |  |
| failed_logins | INTEGER | no |  |
| locked_until | DATETIME | yes |  |
| created_at | DATETIME | no |  |

## area_unit_conversion (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| district_id | INTEGER | no | → admin_unit.id |
| unit | VARCHAR(20) | no |  |
| hectares | DOUBLE | no |  |

## asset (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| kind | VARCHAR(30) | no |  |
| name | TEXT | no |  |
| reach_id | INTEGER | yes | → canal_reach.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| status | VARCHAR(20) | no |  |
| running_hours | DOUBLE | no |  |
| energy_kwh | DOUBLE | no |  |
| installed_on | DATE | yes |  |
| pm_interval_days | INTEGER | no |  |
| last_pm | DATE | yes |  |
| command_ha | DOUBLE | yes |  |

## audit_log

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| ts | VARCHAR(40) | no |  |
| username | VARCHAR(80) | no |  |
| action | VARCHAR(60) | no |  |
| target | TEXT | no |  |
| detail | JSONB | no |  |
| prev_hash | VARCHAR(64) | no |  |
| hash | VARCHAR(64) | no |  |

## block_assessment (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| block_id | INTEGER | no | → admin_unit.id |
| assessment_year | INTEGER | no |  |
| category | VARCHAR(20) | no |  |

## canal_reach (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| canal_code | VARCHAR(60) | no |  |
| canal_type | VARCHAR(20) | no |  |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| from_node_id | INTEGER | no | → network_node.id |
| to_node_id | INTEGER | no | → network_node.id |
| ch_from_km | DOUBLE | no |  |
| ch_to_km | DOUBLE | no |  |
| design_discharge_cumec | DOUBLE | no |  |
| bed_width_m | DOUBLE | yes |  |
| fsd_m | DOUBLE | yes |  |
| bed_slope | DOUBLE | yes |  |
| lining | VARCHAR(30) | yes |  |
| cca_ha | DOUBLE | yes |  |
| condition | VARCHAR(20) | no |  |
| last_desilted | DATE | yes |  |
| op_status | VARCHAR(20) | no |  |
| is_tail | BOOLEAN | no |  |
| conveyance_efficiency | DOUBLE | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| geom | LINESTRING | yes |  |

## crop (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(30) | no |  |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| is_paddy | BOOLEAN | no |  |
| stress_weight | JSONB | no |  |

## crop_coefficient (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| crop_id | INTEGER | no | → crop.id |
| stage | VARCHAR(20) | no |  |
| day_from | INTEGER | no |  |
| day_to | INTEGER | no |  |
| kc_start | DOUBLE | no |  |
| kc_end | DOUBLE | no |  |

## crop_survey (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| parcel_id | BIGINT | no | → parcel.id |
| year | INTEGER | no |  |
| season | VARCHAR(10) | no |  |
| origin | VARCHAR(20) | no |  |
| crop_id | INTEGER | no | → crop.id |
| area_ha | DOUBLE | no |  |
| sowing_date | DATE | yes |  |
| irrigated | BOOLEAN | yes |  |
| confidence | DOUBLE | yes |  |
| yield_kg_ha | DOUBLE | yes |  |
| verified_by | TEXT | yes |  |
| lat | DOUBLE | yes |  |
| lon | DOUBLE | yes |  |

## data_source (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(40) | no |  |
| name | TEXT | no |  |
| kind | VARCHAR(30) | no |  |
| mode | VARCHAR(20) | no |  |
| config | JSONB | no |  |
| schedule_minutes | INTEGER | yes |  |
| enabled | BOOLEAN | no |  |
| last_attempt | DATETIME | yes |  |
| last_success | DATETIME | yes |  |
| last_error | TEXT | yes |  |

## demand_result (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| run_id | INTEGER | no | → demand_run.id |
| outlet_id | INTEGER | no | → outlet.id |
| crop_id | INTEGER | no | → crop.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| area_ha | DOUBLE | no |  |
| stage | VARCHAR(20) | no |  |
| etc_mm | DOUBLE | no |  |
| net_mm | DOUBLE | no |  |
| gross_mm | DOUBLE | no |  |
| gross_m3 | DOUBLE | no |  |
| at_outlet_m3 | DOUBLE | no |  |
| inputs | JSONB | no |  |

## demand_run (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| unit_id | INTEGER | no | → irrigation_unit.id |
| period_start | DATE | no |  |
| days | INTEGER | no |  |
| params | JSONB | no |  |
| created_by | TEXT | no |  |

## gauge_reading (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| reach_id | INTEGER | no | → canal_reach.id |
| reading_date | DATE | no |  |
| q_head_cumec | DOUBLE | no |  |
| q_tail_cumec | DOUBLE | yes |  |
| level_m | DOUBLE | yes |  |
| entered_by | TEXT | yes |  |

## import_batch (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| kind | VARCHAR(30) | no |  |
| file_name | TEXT | no |  |
| file_sha256 | VARCHAR(64) | no |  |
| rows | JSONB | no |  |
| errors | JSONB | no |  |
| warnings | JSONB | no |  |
| status | VARCHAR(20) | no |  |
| created_by | TEXT | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |

## inspection (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| client_uuid | VARCHAR(40) | no |  |
| reach_id | INTEGER | no | → canal_reach.id |
| inspected_at | DATETIME | no |  |
| condition | VARCHAR(20) | no |  |
| op_status | VARCHAR(20) | no |  |
| notes | TEXT | no |  |
| lat | DOUBLE | yes |  |
| lon | DOUBLE | yes |  |
| photo_file | TEXT | yes |  |
| inspected_by | TEXT | no |  |

## irrigation_unit (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| level | VARCHAR(20) | no |  |
| code | VARCHAR(40) | no |  |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| parent_id | INTEGER | yes | → irrigation_unit.id |
| path | VARCHAR(200) | no |  |

## job

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| kind | VARCHAR(40) | no |  |
| params | JSONB | no |  |
| status | VARCHAR(20) | no |  |
| attempts | INTEGER | no |  |
| run_after | DATETIME | no |  |
| started_at | DATETIME | yes |  |
| finished_at | DATETIME | yes |  |
| result | JSONB | yes |  |
| error | TEXT | yes |  |
| created_by | TEXT | no |  |
| created_at | DATETIME | no |  |

## kpi_definition (P)

| Column | Type | Null | Key |
|---|---|---|---|
| code | VARCHAR(30) | no | PK |
| name_en | TEXT | no |  |
| name_hi | TEXT | no |  |
| formula | TEXT | no |  |
| unit | VARCHAR(20) | no |  |
| data_source | TEXT | no |  |
| frequency | VARCHAR(20) | no |  |
| owner_role | VARCHAR(30) | no |  |
| baseline | DOUBLE | yes |  |
| target | DOUBLE | yes |  |
| higher_is_better | BOOLEAN | no |  |

## kpi_value (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| kpi_code | VARCHAR(30) | no | → kpi_definition.code |
| unit_id | INTEGER | no | → irrigation_unit.id |
| period_start | DATE | no |  |
| period_end | DATE | no |  |
| value | DOUBLE | yes |  |
| numerator | DOUBLE | yes |  |
| denominator | DOUBLE | yes |  |
| note | TEXT | no |  |

## landholder (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| parcel_id | BIGINT | no | → parcel.id |
| name | TEXT | no |  |
| name_latin | TEXT | no |  |
| father_name | TEXT | yes |  |
| contact | TEXT | yes |  |
| share | DOUBLE | no |  |
| valid_from | DATE | no |  |
| valid_to | DATE | yes |  |

## model_version (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| use_case | VARCHAR(40) | no |  |
| version | VARCHAR(30) | no |  |
| training_period | TEXT | no |  |
| metrics | JSONB | no |  |
| baseline_metrics | JSONB | no |  |
| beats_baseline | BOOLEAN | no |  |
| status | VARCHAR(20) | no |  |
| approver | TEXT | yes |  |

## network_node (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| kind | VARCHAR(30) | no |  |
| geom | POINT | yes |  |

## observation_well (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| kind | VARCHAR(20) | no |  |
| block_id | INTEGER | yes | → admin_unit.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| geom | POINT | yes |  |

## outlet (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| reach_id | INTEGER | no | → canal_reach.id |
| chainage_km | DOUBLE | no |  |
| design_discharge_cumec | DOUBLE | no |  |
| cca_ha | DOUBLE | no |  |
| potential_created_ha | DOUBLE | yes |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| geom | POINT | yes |  |
| command_geom | POLYGON | yes |  |

## parcel (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| ulpin | VARCHAR(20) | yes |  |
| village_id | INTEGER | no | → admin_unit.id |
| khasra_no | VARCHAR(40) | no |  |
| khatauni_ref | TEXT | yes |  |
| khatauni_date | DATE | yes |  |
| record_area_ha | DOUBLE | no |  |
| map_area_ha | DOUBLE | yes |  |
| outlet_id | INTEGER | yes | → outlet.id |
| unit_id | INTEGER | yes | → irrigation_unit.id |
| valid_from | DATE | no |  |
| valid_to | DATE | yes |  |
| geom | MULTIPOLYGON | yes |  |

## parcel_command

| Column | Type | Null | Key |
|---|---|---|---|
| parcel_id | BIGINT | no | PK → parcel.id |
| outlet_id | INTEGER | no | PK → outlet.id |
| area_ha | DOUBLE | no |  |

## parcel_feature (P)

| Column | Type | Null | Key |
|---|---|---|---|
| parcel_id | BIGINT | no | PK → parcel.id |
| year | INTEGER | no | PK |
| season | VARCHAR(10) | no | PK |
| values | JSONB | no |  |

## parcel_history (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| parcel_id | BIGINT | no | → parcel.id |
| event | VARCHAR(30) | no |  |
| effective_date | DATE | no |  |
| related_parcel_ids | JSONB | no |  |
| detail | JSONB | no |  |
| entered_by | TEXT | no |  |

## rate_item (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(40) | no |  |
| description | TEXT | no |  |
| unit | VARCHAR(20) | no |  |
| stage | INTEGER | no |  |
| rate_inr | DOUBLE | yes |  |
| om_percent | DOUBLE | no |  |

## review_item (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| kind | VARCHAR(30) | no |  |
| parcel_id | BIGINT | no | → parcel.id |
| unit_id | INTEGER | yes | → irrigation_unit.id |
| detail | JSONB | no |  |
| status | VARCHAR(20) | no |  |
| decision_note | TEXT | yes |  |
| decided_by | TEXT | yes |  |

## roadmap_scenario (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| name | TEXT | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| params | JSONB | no |  |
| result | JSONB | no |  |
| created_by | TEXT | no |  |

## roster (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| plan_id | INTEGER | yes | → allocation_plan.id |
| canal_code | VARCHAR(60) | no |  |
| roster_date | DATE | no |  |
| is_open | BOOLEAN | no |  |
| discharge_cumec | DOUBLE | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |

## scada_site (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| name | TEXT | no |  |
| kind | VARCHAR(30) | no |  |
| reach_id | INTEGER | yes | → canal_reach.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| stage | INTEGER | no |  |
| factors | JSONB | no |  |
| equipment | JSONB | no |  |
| limits | JSONB | no |  |
| geom | POINT | yes |  |

## setting

| Column | Type | Null | Key |
|---|---|---|---|
| key | VARCHAR(60) | no | PK |
| value | JSONB | no |  |
| description | TEXT | no |  |

## structure (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(60) | no |  |
| kind | VARCHAR(30) | no |  |
| name | TEXT | no |  |
| reach_id | INTEGER | yes | → canal_reach.id |
| chainage_km | DOUBLE | yes |  |
| condition | VARCHAR(20) | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| geom | POINT | yes |  |

## telemetry

| Column | Type | Null | Key |
|---|---|---|---|
| site_id | INTEGER | no | PK → scada_site.id |
| metric | VARCHAR(30) | no | PK |
| ts | DATETIME | no | PK |
| value | DOUBLE | yes |  |
| received_at | DATETIME | no |  |
| source | VARCHAR(120) | no |  |
| quality_status | VARCHAR(20) | no |  |
| is_synthetic | BOOLEAN | no |  |

## unit_admin_map (P)

| Column | Type | Null | Key |
|---|---|---|---|
| irrigation_unit_id | INTEGER | no | PK → irrigation_unit.id |
| admin_unit_id | INTEGER | no | PK → admin_unit.id |

## user_session

| Column | Type | Null | Key |
|---|---|---|---|
| token_hash | VARCHAR(64) | no | PK |
| user_id | INTEGER | no | → app_user.id |
| created_at | DATETIME | no |  |
| last_seen | DATETIME | no |  |
| mfa_ok | BOOLEAN | no |  |

## water_level (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| well_id | INTEGER | no | → observation_well.id |
| measured_on | DATE | no |  |
| season | VARCHAR(20) | no |  |
| depth_mbgl | DOUBLE | no |  |

## weather (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | BIGINT | no | PK |
| station | VARCHAR(60) | no |  |
| obs_date | DATE | no |  |
| lat | DOUBLE | no |  |
| elevation_m | DOUBLE | no |  |
| tmin_c | DOUBLE | no |  |
| tmax_c | DOUBLE | no |  |
| rh_mean | DOUBLE | yes |  |
| wind_ms | DOUBLE | yes |  |
| solar_mj | DOUBLE | yes |  |
| rain_mm | DOUBLE | no |  |

## work_order (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| asset_id | INTEGER | no | → asset.id |
| unit_id | INTEGER | no | → irrigation_unit.id |
| kind | VARCHAR(20) | no |  |
| description | TEXT | no |  |
| opened_at | DATETIME | no |  |
| due_on | DATE | yes |  |
| closed_at | DATETIME | yes |  |
| status | VARCHAR(20) | no |  |
| closure_note | TEXT | yes |  |
| created_by | TEXT | no |  |

## works_progress (P)

| Column | Type | Null | Key |
|---|---|---|---|
| id | INTEGER | no | PK |
| name | TEXT | no |  |
| unit_id | INTEGER | no | → irrigation_unit.id |
| sanctioned_inr | DOUBLE | no |  |
| spent_inr | DOUBLE | no |  |
| physical_pct | DOUBLE | no |  |
| as_of | DATE | no |  |

# Import file columns

Columns marked * are required. Files are CSV or Excel; canals, outlets and parcels also accept Shapefile (.zip), GeoPackage, KML, GeoJSON and DXF.

- **admin_units**: level*, lgd_code*, name_en*, name_hi*, parent_lgd
- **irrigation_units**: level*, code*, name_en*, name_hi*, parent_code
- **unit_map**: unit_code*, lgd_code*
- **canals**: code*, canal_code*, canal_type*, name_en*, name_hi*, ch_from_km*, ch_to_km*, design_discharge_cumec*, unit_code*, is_tail*, cca_ha, bed_width_m, fsd_m, bed_slope, lining, condition, last_desilted, conveyance_efficiency
- **outlets**: code*, reach_code*, chainage_km*, design_discharge_cumec*, cca_ha*, potential_created_ha, lon*, lat*
- **structures**: code*, kind*, name*, reach_code, chainage_km, condition, unit_code*, lon*, lat*
- **gauges**: reach_code*, reading_date*, q_head_cumec*, q_tail_cumec, level_m
- **wells**: code*, kind*, block_lgd*, unit_code*, lon*, lat*
- **water_levels**: well_code*, measured_on*, season*, depth_mbgl*
- **block_assessment**: block_lgd*, assessment_year*, category*
- **area_units**: district_lgd*, unit*, hectares*
- **parcels**: village_lgd*, khasra_no*, area*, area_unit, ulpin, khatauni_ref, khatauni_date, valid_from
- **landholders**: village_lgd*, khasra_no*, name*, father_name, contact, share, valid_from
- **crop_survey**: village_lgd*, khasra_no*, year*, season*, origin*, crop_code*, area_ha*, sowing_date, irrigated
- **satellite_features**: village_lgd*, khasra_no*, year*, season*, values*
- **weather**: station*, obs_date*, lat*, elevation_m*, tmin_c*, tmax_c*, rh_mean, wind_ms, solar_mj, rain_mm*
- **scada_sites**: code*, name*, kind*, reach_code, unit_code*, stage, lon*, lat*, discharge*, cca*, gap*, tail_shortage*, losses*, structure_condition*, power_network*, access_security*, equipment, flow_max, level_max
- **telemetry**: site_code*, metric*, ts*, value
- **assets**: code*, kind*, name*, reach_code, unit_code*, status, running_hours, energy_kwh, installed_on, pm_interval_days, last_pm, command_ha
- **roster**: canal_code*, roster_date*, is_open*, discharge_cumec*
- **works**: name*, unit_code*, sanctioned_inr*, spent_inr*, physical_pct*, as_of*
