"""Module D1 and D2: roadmap planner and read-only telemetry. No endpoint here can write to field equipment."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Response
from geoalchemy2.functions import ST_X, ST_Y
from pydantic import BaseModel, Field
from sqlalchemy import func

from ..engine import roadmap as rm
from ..models import CanalReach, GaugeReading, RateItem, RoadmapScenario, ScadaSite, Telemetry
from ..reports.docs import roadmap_docx, roadmap_xlsx
from .common import (Ctx, Depends, Session, audit, date, fetch, get_db, get_setting, in_scope, need, now, page, row,
                     scoped, select)

r = APIRouter(prefix="/scada", tags=["scada"])


@r.get("/sites")
def sites(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    w = get_setting(db, "roadmap_weights")
    out = []
    for s, x, y in db.execute(scoped(select(ScadaSite, ST_X(ScadaSite.geom), ST_Y(ScadaSite.geom)), ScadaSite, c)
                              .order_by(ScadaSite.code)):
        out.append({**row(s), "lon": x, "lat": y, "score": rm.score(s.factors, w)})
    return {"sites": out, "weights": w, "factors": rm.FACTORS}


@r.get("/live")
def live(c: Ctx = Depends(need("scada.view")), db: Session = Depends(get_db)):
    latest = {}
    q = (select(Telemetry).join(ScadaSite, ScadaSite.id == Telemetry.site_id)
         .where(Telemetry.ts > now() - timedelta(days=2)).distinct(Telemetry.site_id, Telemetry.metric)
         .order_by(Telemetry.site_id, Telemetry.metric, Telemetry.ts.desc()))
    for t in db.scalars(scoped(q, ScadaSite, c)):
        latest.setdefault(t.site_id, {})[t.metric] = {"value": t.value, "ts": t.ts.isoformat(), "quality": t.quality_status}
    rows = []
    for s in db.scalars(scoped(select(ScadaSite).where(ScadaSite.stage >= 1), ScadaSite, c).order_by(ScadaSite.code)):
        m = latest.get(s.id, {})
        ts = max((v["ts"] for v in m.values()), default=None)
        rows.append({"id": s.id, "code": s.code, "name": s.name, "kind": s.kind, "metrics": m, "last_ts": ts,
                     "is_synthetic": s.is_synthetic})
    return rows


@r.get("/sites/{id_}/series")
def series(id_: int, metric: str = "flow", hours: int = 48, c: Ctx = Depends(need("scada.view")),
           db: Session = Depends(get_db)):
    s = fetch(db, ScadaSite, id_, c)
    rows = db.scalars(select(Telemetry).where(Telemetry.site_id == id_, Telemetry.metric == metric,
                                              Telemetry.ts > now() - timedelta(hours=min(hours, 24 * 60)))
                      .order_by(Telemetry.ts).limit(6000))
    pts = [[t.ts.isoformat(), t.value, t.quality_status] for t in rows]
    good = sum(p[2] == "good" for p in pts)
    return {"site": s.code, "metric": metric, "points": pts, "is_synthetic": s.is_synthetic,
            "good_share": round(good / len(pts), 4) if pts else None}


# ---------- rate table ----------
class Rate(BaseModel):
    description: str = Field(max_length=200)
    unit: str = Field(max_length=20)
    stage: int = Field(ge=0, le=3)
    rate_inr: float | None = Field(None, ge=0)
    om_percent: float = Field(0, ge=0, le=100)


@r.get("/rates")
def rates(c: Ctx = Depends(need("scada.plan")), db: Session = Depends(get_db)):
    return [row(x) for x in db.scalars(select(RateItem).order_by(RateItem.stage, RateItem.code))]


@r.put("/rates/{code}")
def set_rate(code: str, b: Rate, c: Ctx = Depends(need("scada.plan")), db: Session = Depends(get_db)):
    x = db.scalar(select(RateItem).where(RateItem.code == code))
    old = row(x) if x else None
    if not x:
        x = RateItem(code=code[:40])
        db.add(x)
    for k, v in b.model_dump().items():
        setattr(x, k, v)
    x.source, x.is_synthetic, x.quality_status = f"entered by {c.user.username}", False, "good"
    audit(db, c.user.username, "rate_changed", code, old=old, new=b.model_dump())
    db.commit()
    return {"ok": True}


# ---------- scenarios ----------
class ScenarioIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    unit_id: int | None = None
    weights: dict[str, float] | None = None
    n_sites: int = Field(ge=1, le=5000)
    years: int = Field(ge=1, le=15)
    stages: list[int] = Field(min_length=1, max_length=4)
    volume_m3_year: float | None = Field(None, gt=0)
    saving_low: float = Field(ge=0, le=0.5)
    saving_high: float = Field(ge=0, le=0.5)
    value_per_m3: float | None = Field(None, ge=0)
    discount: float = Field(0.1, ge=0, le=0.3)
    life_years: int = Field(15, ge=2, le=40)


def annual_volume(db: Session, unit_path_filter, c: Ctx) -> float:
    """Volume entering the user's canals over the last 365 days, from gauge records at reaches without a parent in scope."""
    ids = db.execute(scoped(select(CanalReach.id, CanalReach.from_node_id, CanalReach.to_node_id), CanalReach, c)
                     .where(CanalReach.unit_id.in_(unit_path_filter))).all()
    ends = {b for _, _, b in ids}
    heads = [i for i, a, _ in ids if a not in ends]
    v = db.scalar(select(func.sum(GaugeReading.q_head_cumec)).where(
        GaugeReading.reach_id.in_(heads), GaugeReading.reading_date > date.today() - timedelta(days=365)))
    return float(v or 0) * 86400


@r.post("/scenarios")
def create_scenario(b: ScenarioIn, c: Ctx = Depends(need("scada.plan")), db: Session = Depends(get_db)):
    unit = in_scope(db, b.unit_id, c)
    if b.saving_high < b.saving_low:
        raise HTTPException(422, "The high saving must not be below the low saving")
    if set(b.stages) - {0, 1, 2, 3}:
        raise HTTPException(422, "Stages run from 0 to 3")
    w = b.weights or get_setting(db, "roadmap_weights")
    if any(v < 0 for v in w.values()) or sum(w.get(f, 0) for f in rm.FACTORS) <= 0:
        raise HTTPException(422, "Weights must not be negative and must not all be zero")
    from ..models import IrrigationUnit
    sub = select(IrrigationUnit.id).where(IrrigationUnit.path.like(unit.path + "%"))
    reach = {x.id: x for x in db.scalars(select(CanalReach))}
    ss = db.scalars(select(ScadaSite).where(ScadaSite.unit_id.in_(sub))).all()
    if not ss:
        raise HTTPException(422, "No candidate sites in this unit")
    data = [{**row(s), "cca_ha": (reach[s.reach_id].cca_ha or 0) if s.reach_id else 0} for s in ss]
    rt = {x.code: row(x) for x in db.scalars(select(RateItem))}
    vol = b.volume_m3_year or annual_volume(db, sub, c)
    params = {**b.model_dump(exclude={"name", "unit_id"}), "weights": w, "volume_m3_year": vol}
    res = rm.scenario(data, rt, params)
    x = RoadmapScenario(name=b.name, unit_id=unit.id, params=params, result=res, created_by=c.user.username,
                        source="roadmap planner", quality_status="good",
                        is_synthetic=any(s.is_synthetic for s in ss) or any(v["is_synthetic"] for v in rt.values()))
    db.add(x)
    db.flush()
    audit(db, c.user.username, "scenario_created", f"scenario:{x.id}", name=b.name)
    db.commit()
    return {"id": x.id}


@r.get("/scenarios")
def scenarios(c: Ctx = Depends(need("scada.plan")), db: Session = Depends(get_db)):
    _, rows = page(db, scoped(select(RoadmapScenario), RoadmapScenario, c).order_by(RoadmapScenario.id.desc()), 30, 0)
    return [row(x) for x in rows]


@r.get("/scenarios/{id_}/export.{fmt}")
def export(id_: int, fmt: str, c: Ctx = Depends(need("scada.plan")), db: Session = Depends(get_db)):
    x = fetch(db, RoadmapScenario, id_, c)
    if fmt not in ("docx", "xlsx"):
        raise HTTPException(404)
    body = roadmap_docx(row(x)) if fmt == "docx" else roadmap_xlsx(row(x))
    audit(db, c.user.username, "export", f"scenario:{id_}", format=fmt)
    db.commit()
    mt = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[fmt]
    return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="scada_roadmap_{id_}.{fmt}"'})
