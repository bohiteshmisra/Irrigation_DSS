"""Core data model. Geometry is stored in EPSG:4326; areas and lengths are computed as geodesic values."""
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as mc


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSONB, list: JSONB, datetime: DateTime(timezone=True), str: Text}


class Rec:
    """Provenance carried by every record."""
    source: Mapped[str] = mc(String(120), default="manual")
    recorded_at: Mapped[datetime] = mc(server_default=func.now())
    quality_status: Mapped[str] = mc(String(20), default="unverified")
    is_synthetic: Mapped[bool] = mc(Boolean, default=False, index=True)


def fk(target: str, **kw):
    return mc(ForeignKey(target), index=True, **kw)


# ---------- hierarchies ----------
class AdminUnit(Rec, Base):
    __tablename__ = "admin_unit"
    id: Mapped[int] = mc(primary_key=True)
    level: Mapped[str] = mc(String(20))  # state district tehsil block gram_panchayat village
    lgd_code: Mapped[str] = mc(String(30), unique=True)
    name_en: Mapped[str]
    name_hi: Mapped[str]
    parent_id: Mapped[int | None] = fk("admin_unit.id")
    geom = mc(Geometry("MULTIPOLYGON", 4326), nullable=True)


class IrrigationUnit(Rec, Base):
    __tablename__ = "irrigation_unit"
    id: Mapped[int] = mc(primary_key=True)
    level: Mapped[str] = mc(String(20))  # state zone circle division subdivision section
    code: Mapped[str] = mc(String(40), unique=True)
    name_en: Mapped[str]
    name_hi: Mapped[str]
    parent_id: Mapped[int | None] = fk("irrigation_unit.id")
    path: Mapped[str] = mc(String(200), index=True)  # "/1/4/9/" - used for jurisdiction checks


class UnitAdminMap(Rec, Base):
    __tablename__ = "unit_admin_map"
    irrigation_unit_id: Mapped[int] = mc(ForeignKey("irrigation_unit.id"), primary_key=True)
    admin_unit_id: Mapped[int] = mc(ForeignKey("admin_unit.id"), primary_key=True)


# ---------- users, sessions, audit ----------
class User(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mc(primary_key=True)
    username: Mapped[str] = mc(String(80), unique=True)
    full_name: Mapped[str]
    role: Mapped[str] = mc(String(30))
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    outlet_id: Mapped[int | None] = mc(ForeignKey("outlet.id"))
    password_hash: Mapped[str]
    totp_secret: Mapped[str | None]  # encrypted
    mfa_enabled: Mapped[bool] = mc(default=False)
    active: Mapped[bool] = mc(default=True)
    must_change_password: Mapped[bool] = mc(default=True)
    failed_logins: Mapped[int] = mc(default=0)
    locked_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mc(server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_session"
    token_hash: Mapped[str] = mc(String(64), primary_key=True)
    user_id: Mapped[int] = fk("app_user.id")
    created_at: Mapped[datetime] = mc(server_default=func.now())
    last_seen: Mapped[datetime] = mc(server_default=func.now())
    mfa_ok: Mapped[bool] = mc(default=False)


class AuditLog(Base):
    __tablename__ = "audit_log"  # append-only (trigger) and hash-chained
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    ts: Mapped[str] = mc(String(40))
    username: Mapped[str] = mc(String(80), index=True)
    action: Mapped[str] = mc(String(60), index=True)
    target: Mapped[str]
    detail: Mapped[dict]
    prev_hash: Mapped[str] = mc(String(64))
    hash: Mapped[str] = mc(String(64))


# ---------- Module A ----------
class NetworkNode(Rec, Base):
    __tablename__ = "network_node"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    kind: Mapped[str] = mc(String(30))
    geom = mc(Geometry("POINT", 4326))


class CanalReach(Rec, Base):
    __tablename__ = "canal_reach"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    canal_code: Mapped[str] = mc(String(60), index=True)
    canal_type: Mapped[str] = mc(String(20))  # main branch distributary minor
    name_en: Mapped[str]
    name_hi: Mapped[str]
    from_node_id: Mapped[int] = fk("network_node.id")
    to_node_id: Mapped[int] = fk("network_node.id")
    ch_from_km: Mapped[float]
    ch_to_km: Mapped[float]
    design_discharge_cumec: Mapped[float]
    bed_width_m: Mapped[float | None]
    fsd_m: Mapped[float | None]
    bed_slope: Mapped[float | None]
    lining: Mapped[str | None] = mc(String(30))
    cca_ha: Mapped[float | None]
    condition: Mapped[str] = mc(String(20), default="unknown")  # good fair poor unknown
    last_desilted: Mapped[date | None]
    op_status: Mapped[str] = mc(String(20), default="running")  # running closed breach silted
    is_tail: Mapped[bool] = mc(default=False)
    conveyance_efficiency: Mapped[float] = mc(default=0.95)
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    geom = mc(Geometry("LINESTRING", 4326))


class Structure(Rec, Base):
    __tablename__ = "structure"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    kind: Mapped[str] = mc(String(30))
    name: Mapped[str]
    reach_id: Mapped[int | None] = fk("canal_reach.id")
    chainage_km: Mapped[float | None]
    condition: Mapped[str] = mc(String(20), default="unknown")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    geom = mc(Geometry("POINT", 4326))


class Outlet(Rec, Base):
    __tablename__ = "outlet"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    reach_id: Mapped[int] = fk("canal_reach.id")
    chainage_km: Mapped[float]
    design_discharge_cumec: Mapped[float]
    cca_ha: Mapped[float]
    potential_created_ha: Mapped[float | None]
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    geom = mc(Geometry("POINT", 4326))
    command_geom = mc(Geometry("POLYGON", 4326), nullable=True)


class GaugeReading(Rec, Base):
    __tablename__ = "gauge_reading"
    __table_args__ = (UniqueConstraint("reach_id", "reading_date"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    reach_id: Mapped[int] = mc(ForeignKey("canal_reach.id"))
    reading_date: Mapped[date] = mc(Date, index=True)
    q_head_cumec: Mapped[float]
    q_tail_cumec: Mapped[float | None]
    level_m: Mapped[float | None]
    entered_by: Mapped[str | None]


class Inspection(Rec, Base):
    __tablename__ = "inspection"
    id: Mapped[int] = mc(primary_key=True)
    client_uuid: Mapped[str] = mc(String(40), unique=True)  # makes offline re-sync idempotent
    reach_id: Mapped[int] = fk("canal_reach.id")
    inspected_at: Mapped[datetime]
    condition: Mapped[str] = mc(String(20))
    op_status: Mapped[str] = mc(String(20))
    notes: Mapped[str] = mc(default="")
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    photo_file: Mapped[str | None]
    inspected_by: Mapped[str]


class ObservationWell(Rec, Base):
    __tablename__ = "observation_well"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    kind: Mapped[str] = mc(String(20), default="well")
    block_id: Mapped[int | None] = fk("admin_unit.id")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    geom = mc(Geometry("POINT", 4326))


class WaterLevel(Rec, Base):
    __tablename__ = "water_level"
    __table_args__ = (UniqueConstraint("well_id", "measured_on"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    well_id: Mapped[int] = mc(ForeignKey("observation_well.id"))
    measured_on: Mapped[date] = mc(Date, index=True)
    season: Mapped[str] = mc(String(20))  # pre_monsoon post_monsoon other
    depth_mbgl: Mapped[float]


class BlockAssessment(Rec, Base):
    __tablename__ = "block_assessment"  # official category, uploaded, never calculated here
    __table_args__ = (UniqueConstraint("block_id", "assessment_year"),)
    id: Mapped[int] = mc(primary_key=True)
    block_id: Mapped[int] = mc(ForeignKey("admin_unit.id"))
    assessment_year: Mapped[int]
    category: Mapped[str] = mc(String(20))


# ---------- Module B ----------
class Parcel(Rec, Base):
    __tablename__ = "parcel"
    __table_args__ = (UniqueConstraint("village_id", "khasra_no", "valid_from"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    ulpin: Mapped[str | None] = mc(String(20), index=True)
    village_id: Mapped[int] = mc(ForeignKey("admin_unit.id"))
    khasra_no: Mapped[str] = mc(String(40))
    khatauni_ref: Mapped[str | None]
    khatauni_date: Mapped[date | None]
    record_area_ha: Mapped[float]
    map_area_ha: Mapped[float | None]
    outlet_id: Mapped[int | None] = fk("outlet.id")  # outlet covering the largest share
    unit_id: Mapped[int | None] = fk("irrigation_unit.id")
    valid_from: Mapped[date] = mc(Date)
    valid_to: Mapped[date | None]
    geom = mc(Geometry("MULTIPOLYGON", 4326), nullable=True)


class ParcelCommand(Base):
    __tablename__ = "parcel_command"
    parcel_id: Mapped[int] = mc(ForeignKey("parcel.id"), primary_key=True)
    outlet_id: Mapped[int] = mc(ForeignKey("outlet.id"), primary_key=True)
    area_ha: Mapped[float]


class ParcelHistory(Rec, Base):
    __tablename__ = "parcel_history"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    parcel_id: Mapped[int] = fk("parcel.id")
    event: Mapped[str] = mc(String(30))  # partition mutation correction
    effective_date: Mapped[date]
    related_parcel_ids: Mapped[list] = mc(default=list)
    detail: Mapped[dict] = mc(default=dict)
    entered_by: Mapped[str]


class Landholder(Rec, Base):
    __tablename__ = "landholder"  # restricted: read only through /land/parcels/{id}/reveal
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    parcel_id: Mapped[int] = fk("parcel.id")
    name: Mapped[str]
    name_latin: Mapped[str] = mc(index=True)
    father_name: Mapped[str | None]
    contact: Mapped[str | None]
    share: Mapped[float] = mc(default=1.0)
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]


class ReviewItem(Rec, Base):
    __tablename__ = "review_item"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    kind: Mapped[str] = mc(String(30), index=True)  # area_mismatch no_outlet crop_mismatch
    parcel_id: Mapped[int] = fk("parcel.id")
    unit_id: Mapped[int | None] = fk("irrigation_unit.id")
    detail: Mapped[dict]
    status: Mapped[str] = mc(String(20), default="open", index=True)
    decision_note: Mapped[str | None]
    decided_by: Mapped[str | None]


class AreaUnit(Rec, Base):
    __tablename__ = "area_unit_conversion"
    __table_args__ = (UniqueConstraint("district_id", "unit"),)
    id: Mapped[int] = mc(primary_key=True)
    district_id: Mapped[int] = mc(ForeignKey("admin_unit.id"))
    unit: Mapped[str] = mc(String(20))  # bigha biswa
    hectares: Mapped[float]


# ---------- Module C ----------
class Crop(Rec, Base):
    __tablename__ = "crop"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(30), unique=True)
    name_en: Mapped[str]
    name_hi: Mapped[str]
    is_paddy: Mapped[bool] = mc(default=False)
    stress_weight: Mapped[dict] = mc(default=dict)  # stage -> priority weight for the optimiser


class CropCoefficient(Rec, Base):
    __tablename__ = "crop_coefficient"
    id: Mapped[int] = mc(primary_key=True)
    crop_id: Mapped[int] = fk("crop.id")
    stage: Mapped[str] = mc(String(20))  # initial development mid late
    day_from: Mapped[int]
    day_to: Mapped[int]
    kc_start: Mapped[float]
    kc_end: Mapped[float]


class CropSurvey(Rec, Base):
    __tablename__ = "crop_survey"
    __table_args__ = (UniqueConstraint("parcel_id", "year", "season", "origin"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    parcel_id: Mapped[int] = fk("parcel.id")
    year: Mapped[int]
    season: Mapped[str] = mc(String(10))  # kharif rabi zaid
    origin: Mapped[str] = mc(String(20))  # dcs satellite irrigated_record field
    crop_id: Mapped[int] = fk("crop.id")
    area_ha: Mapped[float]
    sowing_date: Mapped[date | None]
    irrigated: Mapped[bool | None]
    confidence: Mapped[float | None]
    yield_kg_ha: Mapped[float | None]
    verified_by: Mapped[str | None]
    lat: Mapped[float | None]
    lon: Mapped[float | None]


class ParcelFeature(Rec, Base):
    __tablename__ = "parcel_feature"  # per-parcel satellite index time series
    parcel_id: Mapped[int] = mc(ForeignKey("parcel.id"), primary_key=True)
    year: Mapped[int] = mc(primary_key=True)
    season: Mapped[str] = mc(String(10), primary_key=True)
    values: Mapped[list]  # NDVI, NDWI and VV steps, equal length for all parcels in a season


class Weather(Rec, Base):
    __tablename__ = "weather"
    __table_args__ = (UniqueConstraint("station", "obs_date"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    station: Mapped[str] = mc(String(60))
    obs_date: Mapped[date] = mc(Date, index=True)
    lat: Mapped[float]
    elevation_m: Mapped[float]
    tmin_c: Mapped[float]
    tmax_c: Mapped[float]
    rh_mean: Mapped[float | None]
    wind_ms: Mapped[float | None]
    solar_mj: Mapped[float | None]
    rain_mm: Mapped[float]


class DemandRun(Rec, Base):
    __tablename__ = "demand_run"
    id: Mapped[int] = mc(primary_key=True)
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    period_start: Mapped[date]
    days: Mapped[int]
    params: Mapped[dict]
    created_by: Mapped[str]


class DemandResult(Rec, Base):
    __tablename__ = "demand_result"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    run_id: Mapped[int] = fk("demand_run.id")
    outlet_id: Mapped[int] = fk("outlet.id")
    crop_id: Mapped[int] = mc(ForeignKey("crop.id"))
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    area_ha: Mapped[float]
    stage: Mapped[str] = mc(String(20))
    etc_mm: Mapped[float]
    net_mm: Mapped[float]
    gross_mm: Mapped[float]
    gross_m3: Mapped[float]
    at_outlet_m3: Mapped[float]  # before conveyance loss; the optimiser adds canal loss itself
    inputs: Mapped[dict]


# ---------- Module D ----------
class AllocationPlan(Rec, Base):
    __tablename__ = "allocation_plan"
    id: Mapped[int] = mc(primary_key=True)
    demand_run_id: Mapped[int] = fk("demand_run.id")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    params: Mapped[dict]
    result: Mapped[dict]
    status: Mapped[str] = mc(String(20), default="proposed")  # proposed approved rejected superseded infeasible
    created_by: Mapped[str]
    decided_by: Mapped[str | None]
    decided_at: Mapped[datetime | None]
    decision_reason: Mapped[str | None]


class Roster(Rec, Base):
    __tablename__ = "roster"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    plan_id: Mapped[int | None] = fk("allocation_plan.id")  # empty for an existing roster entered by the division
    canal_code: Mapped[str] = mc(String(60), index=True)
    roster_date: Mapped[date] = mc(Date, index=True)
    is_open: Mapped[bool]
    discharge_cumec: Mapped[float]
    unit_id: Mapped[int] = fk("irrigation_unit.id")


class ScadaSite(Rec, Base):
    __tablename__ = "scada_site"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    name: Mapped[str]
    kind: Mapped[str] = mc(String(30))
    reach_id: Mapped[int | None] = fk("canal_reach.id")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    stage: Mapped[int] = mc(default=0)
    factors: Mapped[dict]  # survey scores 0-10
    equipment: Mapped[dict] = mc(default=dict)  # rate item code -> quantity, by stage
    limits: Mapped[dict] = mc(default=dict)  # metric -> [min, max]
    geom = mc(Geometry("POINT", 4326))


class RateItem(Rec, Base):
    __tablename__ = "rate_item"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(40), unique=True)
    description: Mapped[str]
    unit: Mapped[str] = mc(String(20))
    stage: Mapped[int]
    rate_inr: Mapped[float | None]
    om_percent: Mapped[float] = mc(default=0)


class RoadmapScenario(Rec, Base):
    __tablename__ = "roadmap_scenario"
    id: Mapped[int] = mc(primary_key=True)
    name: Mapped[str]
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    params: Mapped[dict]
    result: Mapped[dict]
    created_by: Mapped[str]


class Telemetry(Base):
    __tablename__ = "telemetry"  # raw values are insert-only (trigger); monthly partitions
    __table_args__ = ({"postgresql_partition_by": "RANGE (ts)"},)
    site_id: Mapped[int] = mc(ForeignKey("scada_site.id"), primary_key=True)
    metric: Mapped[str] = mc(String(30), primary_key=True)
    ts: Mapped[datetime] = mc(primary_key=True)
    value: Mapped[float | None]
    received_at: Mapped[datetime] = mc(server_default=func.now())
    source: Mapped[str] = mc(String(120))
    quality_status: Mapped[str] = mc(String(20))  # good range spike flatline missing timestamp
    is_synthetic: Mapped[bool] = mc(default=False)


# ---------- Module E ----------
class Asset(Rec, Base):
    __tablename__ = "asset"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(60), unique=True)
    kind: Mapped[str] = mc(String(30))
    name: Mapped[str]
    reach_id: Mapped[int | None] = fk("canal_reach.id")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    status: Mapped[str] = mc(String(20), default="working")
    running_hours: Mapped[float] = mc(default=0)
    energy_kwh: Mapped[float] = mc(default=0)
    installed_on: Mapped[date | None]
    pm_interval_days: Mapped[int] = mc(default=180)
    last_pm: Mapped[date | None]
    command_ha: Mapped[float | None]


class WorkOrder(Rec, Base):
    __tablename__ = "work_order"
    id: Mapped[int] = mc(primary_key=True)
    asset_id: Mapped[int] = fk("asset.id")
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    kind: Mapped[str] = mc(String(20))  # breakdown preventive
    description: Mapped[str]
    opened_at: Mapped[datetime]
    due_on: Mapped[date | None]
    closed_at: Mapped[datetime | None]
    status: Mapped[str] = mc(String(20), default="open")
    closure_note: Mapped[str | None]
    created_by: Mapped[str]


# ---------- Module F ----------
class KpiDefinition(Rec, Base):
    __tablename__ = "kpi_definition"
    code: Mapped[str] = mc(String(30), primary_key=True)
    name_en: Mapped[str]
    name_hi: Mapped[str]
    formula: Mapped[str]
    unit: Mapped[str] = mc(String(20))
    data_source: Mapped[str]
    frequency: Mapped[str] = mc(String(20))
    owner_role: Mapped[str] = mc(String(30))
    baseline: Mapped[float | None]
    target: Mapped[float | None]
    higher_is_better: Mapped[bool] = mc(default=True)


class KpiValue(Rec, Base):
    __tablename__ = "kpi_value"
    __table_args__ = (Index("ix_kpi_lookup", "kpi_code", "unit_id", "period_end"),)
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    kpi_code: Mapped[str] = mc(ForeignKey("kpi_definition.code"))
    unit_id: Mapped[int] = mc(ForeignKey("irrigation_unit.id"))
    period_start: Mapped[date]
    period_end: Mapped[date]
    value: Mapped[float | None]
    numerator: Mapped[float | None]
    denominator: Mapped[float | None]
    note: Mapped[str] = mc(default="")


class Work(Rec, Base):
    __tablename__ = "works_progress"
    id: Mapped[int] = mc(primary_key=True)
    name: Mapped[str]
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    sanctioned_inr: Mapped[float]
    spent_inr: Mapped[float]
    physical_pct: Mapped[float]
    as_of: Mapped[date]


# ---------- Module G ----------
class AlertRule(Rec, Base):
    __tablename__ = "alert_rule"
    code: Mapped[str] = mc(String(30), primary_key=True)
    name_en: Mapped[str]
    name_hi: Mapped[str]
    params: Mapped[dict]
    severity: Mapped[str] = mc(String(10))
    owner_role: Mapped[str] = mc(String(30))
    escalate_hours: Mapped[int]
    enabled: Mapped[bool] = mc(default=True)


class Alert(Rec, Base):
    __tablename__ = "alert"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    rule_code: Mapped[str] = mc(ForeignKey("alert_rule.code"))
    dedup_key: Mapped[str] = mc(String(120), index=True)
    unit_id: Mapped[int] = fk("irrigation_unit.id")
    reach_id: Mapped[int | None] = mc(ForeignKey("canal_reach.id"))
    severity: Mapped[str] = mc(String(10))
    owner_role: Mapped[str] = mc(String(30))
    text_en: Mapped[str]
    text_hi: Mapped[str]
    evidence: Mapped[dict]
    raised_at: Mapped[datetime] = mc(server_default=func.now())
    escalate_at: Mapped[datetime]
    status: Mapped[str] = mc(String(20), default="open", index=True)
    closure_note: Mapped[str | None]
    closed_by: Mapped[str | None]


# ---------- platform ----------
class ModelVersion(Rec, Base):
    __tablename__ = "model_version"
    id: Mapped[int] = mc(primary_key=True)
    use_case: Mapped[str] = mc(String(40))
    version: Mapped[str] = mc(String(30))
    training_period: Mapped[str]
    metrics: Mapped[dict]
    baseline_metrics: Mapped[dict]
    beats_baseline: Mapped[bool]
    status: Mapped[str] = mc(String(20))  # candidate approved rejected
    approver: Mapped[str | None]


class DataSource(Rec, Base):
    __tablename__ = "data_source"
    id: Mapped[int] = mc(primary_key=True)
    code: Mapped[str] = mc(String(40), unique=True)
    name: Mapped[str]
    kind: Mapped[str] = mc(String(30))  # import kind it feeds
    mode: Mapped[str] = mc(String(20), default="file")  # file rest opcua simulator
    config: Mapped[dict] = mc(default=dict)
    schedule_minutes: Mapped[int | None]
    enabled: Mapped[bool] = mc(default=False)
    last_attempt: Mapped[datetime | None]
    last_success: Mapped[datetime | None]
    last_error: Mapped[str | None]


class ImportBatch(Rec, Base):
    __tablename__ = "import_batch"
    id: Mapped[int] = mc(primary_key=True)
    kind: Mapped[str] = mc(String(30))
    file_name: Mapped[str]
    file_sha256: Mapped[str] = mc(String(64))
    rows: Mapped[list]
    errors: Mapped[list]
    warnings: Mapped[list]
    status: Mapped[str] = mc(String(20))  # validated committed failed
    created_by: Mapped[str]
    unit_id: Mapped[int] = fk("irrigation_unit.id")


class Job(Base):
    __tablename__ = "job"
    id: Mapped[int] = mc(BigInteger, primary_key=True)
    kind: Mapped[str] = mc(String(40))
    params: Mapped[dict] = mc(default=dict)
    status: Mapped[str] = mc(String(20), default="queued", index=True)
    attempts: Mapped[int] = mc(default=0)
    run_after: Mapped[datetime] = mc(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    result: Mapped[dict | None]
    error: Mapped[str | None]
    created_by: Mapped[str] = mc(default="system")
    created_at: Mapped[datetime] = mc(server_default=func.now())


class Setting(Base):
    __tablename__ = "setting"  # editable thresholds
    key: Mapped[str] = mc(String(60), primary_key=True)
    value: Mapped[dict]
    description: Mapped[str]
