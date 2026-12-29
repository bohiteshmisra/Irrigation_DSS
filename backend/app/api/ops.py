"""Module G and platform administration: alerts, assistant, users, audit, jobs, models, sources, settings."""
import secrets
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, text

from ..config import settings
from ..kpis import has_demo
from ..models import (Alert, AlertRule, AuditLog, DataSource, IrrigationUnit, Job, ModelVersion, Outlet, Setting, User,
                      UserSession)
from ..security import PRIVILEGED, ROLES, hasher, verify_audit
from .common import Ctx, Depends, Session, audit, fetch, get_db, in_scope, need, now, page, row, scoped, select

r = APIRouter(tags=["operations"])


@r.get("/meta")
def meta(c: Ctx = Depends(need()), db: Session = Depends(get_db)):
    s = settings()
    return {"demo_data": has_demo(db), "assistant": s.assistant_enabled, "basemap_url": s.basemap_url,
            "mfa_enforced": s.require_mfa}


@r.get("/units")
def units(c: Ctx = Depends(need()), db: Session = Depends(get_db)):
    return [row(u) for u in db.scalars(select(IrrigationUnit).where(IrrigationUnit.path.like(c.unit_path + "%"))
                                       .order_by(IrrigationUnit.path))]


# ---------- alerts ----------
@r.get("/alerts")
def alerts(status: str = "active", limit: int = 100, offset: int = 0, c: Ctx = Depends(need("view")),
           db: Session = Depends(get_db)):
    q = scoped(select(Alert), Alert, c)
    q = q.where(Alert.status != "closed") if status == "active" else q.where(Alert.status == status)
    total, rows = page(db, q.order_by(Alert.severity.asc(), Alert.raised_at.desc()), limit, offset)
    rules = {x.code: x for x in db.scalars(select(AlertRule))}
    return {"total": total, "rows": [{**row(a), "rule_en": rules[a.rule_code].name_en,
                                      "rule_hi": rules[a.rule_code].name_hi} for a in rows]}


class Closure(BaseModel):
    note: str = Field(min_length=5, max_length=1000)


@r.post("/alerts/{id_}/close")
def close_alert(id_: int, b: Closure, c: Ctx = Depends(need("alert.manage")), db: Session = Depends(get_db)):
    a = fetch(db, Alert, id_, c)
    if a.status == "closed":
        raise HTTPException(409, "Already closed")
    a.status, a.closure_note, a.closed_by, a.recorded_at = "closed", b.note, c.user.username, now()
    audit(db, c.user.username, "alert_closed", a.dedup_key, note=b.note)
    db.commit()
    return {"ok": True}


# ---------- users ----------
@r.get("/users")
def users(c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    us = db.scalars(scoped(select(User), User, c).order_by(User.username))
    return {"roles": sorted(ROLES), "privileged": sorted(PRIVILEGED), "rows": [row(u) for u in us]}


class UserIn(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9._-]{3,40}$")
    full_name: str = Field(min_length=2, max_length=120)
    role: str
    unit_id: int
    outlet_code: str | None = None


@r.post("/users")
def add_user(b: UserIn, c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    if b.role not in ROLES:
        raise HTTPException(422, "Unknown role")
    in_scope(db, b.unit_id, c)
    if db.scalar(select(User.id).where(User.username == b.username)):
        raise HTTPException(409, "Username is taken")
    outlet = None
    if b.role == "wua":
        outlet = db.scalar(scoped(select(Outlet).where(Outlet.code == b.outlet_code), Outlet, c))
        if not outlet:
            raise HTTPException(422, "A Water User Association account needs a valid outlet code")
    pw = secrets.token_urlsafe(12) + "a1"
    u = User(username=b.username, full_name=b.full_name, role=b.role, unit_id=b.unit_id,
             outlet_id=outlet and outlet.id, password_hash=hasher.hash(pw))
    db.add(u)
    audit(db, c.user.username, "user_created", b.username, role=b.role, unit=b.unit_id)
    db.commit()
    return {"id": u.id, "temporary_password": pw}


class UserEdit(BaseModel):
    active: bool | None = None
    reset_password: bool = False
    reset_mfa: bool = False


@r.post("/users/{id_}")
def edit_user(id_: int, b: UserEdit, c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    u = fetch(db, User, id_, c)
    if u.id == c.user.id:
        raise HTTPException(422, "Another administrator must change your account")
    out = {"ok": True}
    if b.active is not None:
        u.active = b.active
    if b.reset_password:
        pw = secrets.token_urlsafe(12) + "a1"
        u.password_hash, u.must_change_password, u.locked_until, u.failed_logins = hasher.hash(pw), True, None, 0
        out["temporary_password"] = pw
    if b.reset_mfa:
        u.mfa_enabled, u.totp_secret = False, None
    db.execute(delete(UserSession).where(UserSession.user_id == u.id))
    audit(db, c.user.username, "user_changed", u.username, **b.model_dump())
    db.commit()
    return out


# ---------- audit ----------
@r.get("/audit")
def audit_list(action: str = "", username: str = "", limit: int = 100, offset: int = 0, c: Ctx = Depends(need("admin")),
               db: Session = Depends(get_db)):
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action == action)
    if username:
        q = q.where(AuditLog.username == username)
    total, rows = page(db, q.order_by(AuditLog.id.desc()), limit, offset)
    return {"total": total, "rows": [row(x) for x in rows]}


@r.get("/audit/verify")
def audit_verify(c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    return verify_audit(db)


# ---------- settings ----------
@r.get("/settings")
def get_settings(c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    return [row(s) for s in db.scalars(select(Setting).order_by(Setting.key))]


@r.put("/settings/{key}")
def put_setting(key: str, b: dict[str, float], c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    s = db.get(Setting, key)
    if not s:
        raise HTTPException(404)
    if set(b) != set(s.value):
        raise HTTPException(422, f"Expected exactly: {', '.join(s.value)}")
    if any(v < 0 for v in b.values()):
        raise HTTPException(422, "Values must not be negative")
    old = s.value
    # whole-number settings (such as minimum wells) stay whole numbers
    s.value = {k: int(v) if isinstance(old[k], int) and float(v).is_integer() else v for k, v in b.items()}
    audit(db, c.user.username, "setting_changed", key, old=old, new=b)
    db.commit()
    return {"ok": True}


# ---------- jobs, models, sources ----------
JOB_PERMS = {"alerts": "alert.manage", "train_model": "model.train", "link_parcels": "import", "run_connector": "admin"}


class JobIn(BaseModel):
    kind: str
    params: dict = {}


@r.post("/jobs")
def add_job(b: JobIn, c: Ctx = Depends(need("alert.manage", "model.train", "import", "admin")), db: Session = Depends(get_db)):
    if b.kind not in JOB_PERMS or JOB_PERMS[b.kind] not in c.perms:
        raise HTTPException(403, "Your role does not allow this job")
    j = Job(kind=b.kind, params=b.params, created_by=c.user.username)
    db.add(j)
    audit(db, c.user.username, "job_queued", b.kind, params=b.params)
    db.commit()
    return {"id": j.id}


@r.get("/jobs")
def jobs(c: Ctx = Depends(need("import", "admin", "model.train")), db: Session = Depends(get_db)):
    q = select(Job)
    if "admin" not in c.perms:
        q = q.where(Job.created_by == c.user.username)
    return [row(j) for j in db.scalars(q.order_by(Job.id.desc()).limit(50))]


@r.get("/models")
def models(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    return [row(m) for m in db.scalars(select(ModelVersion).order_by(ModelVersion.id.desc()).limit(50))]


@r.post("/models/{id_}/approve")
def approve_model(id_: int, c: Ctx = Depends(need("model.approve")), db: Session = Depends(get_db)):
    m = db.get(ModelVersion, id_)
    if not m:
        raise HTTPException(404)
    if not m.beats_baseline or m.status != "candidate":
        raise HTTPException(409, "Only a candidate that beats its baseline can be approved")
    for o in db.scalars(select(ModelVersion).where(ModelVersion.use_case == m.use_case, ModelVersion.status == "approved")):
        o.status = "retired"
    m.status, m.approver = "approved", c.user.username
    if m.use_case == "crop_classification":
        db.add(Job(kind="classify_crops", created_by=c.user.username, params={
            "year": m.metrics["year"], "season": m.metrics["season"], "version": m.version}))
    audit(db, c.user.username, "model_approved", f"{m.use_case} {m.version}")
    db.commit()
    return {"ok": True}


@r.get("/sources")
def sources(c: Ctx = Depends(need("import", "admin")), db: Session = Depends(get_db)):
    out, t = [], now()
    for s in db.scalars(select(DataSource).order_by(DataSource.code)):
        if not s.enabled:
            h = "off" if s.mode != "file" else "manual"
        elif s.last_error:
            h = "failing"
        elif s.last_success and s.schedule_minutes and t - s.last_success > timedelta(minutes=3 * s.schedule_minutes):
            h = "stale"
        else:
            h = "ok" if s.last_success else "waiting"
        out.append({**row(s), "health": h})
    return out


class SourceEdit(BaseModel):
    mode: str = Field(pattern="^(file|rest|opcua|simulator)$")
    config: dict
    schedule_minutes: int | None = Field(None, ge=1, le=43200)
    enabled: bool


@r.put("/sources/{code}")
def edit_source(code: str, b: SourceEdit, c: Ctx = Depends(need("admin")), db: Session = Depends(get_db)):
    s = db.scalar(select(DataSource).where(DataSource.code == code))
    if not s:
        raise HTTPException(404)
    if any(k in str(b.config).lower() for k in ("password", "bearer ", "secret\"")):
        raise HTTPException(422, "Do not store secrets here. Put them in .env and give the variable name in secret_env")
    if b.enabled and b.mode == "rest" and not str(b.config.get("url", "")).startswith("https://"):
        raise HTTPException(422, "An API connector needs an https:// address")
    if b.enabled and b.mode == "opcua" and not (b.config.get("endpoint") and b.config.get("nodes")):
        raise HTTPException(422, "OPC UA needs an endpoint and a node list")
    s.mode, s.config, s.schedule_minutes, s.enabled, s.last_error = b.mode, b.config, b.schedule_minutes, b.enabled, None
    audit(db, c.user.username, "source_changed", code, **b.model_dump())
    db.commit()
    return {"ok": True}


@r.get("/health", include_in_schema=False)
def health(db: Session = Depends(get_db)):
    """Public liveness check for IIS and the installer. Gives no data."""
    db.execute(text("select 1"))
    beat = db.scalar(select(func.max(Job.finished_at)))
    return {"status": "ok", "database": "ok", "worker_seen": bool(beat and now() - beat < timedelta(minutes=30))}
