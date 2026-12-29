"""Module C: crop survey and water requirement."""
from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, text

from ..engine.demand import DemandParams, crop_period, m3_per_day_to_cusec, mm_ha_to_m3
from ..engine.eto import daily_eto
from ..models import (Crop, CropCoefficient, CropSurvey, DemandResult, DemandRun, IrrigationUnit, ModelVersion, Outlet,
                      Parcel, Weather)
from .common import (Ctx, Depends, Session, audit, date, fetch, get_db, get_setting, in_scope, need, page, row, scoped,
                     select)

r = APIRouter(prefix="/crop", tags=["crops and water requirement"])


def season_of(d: date) -> tuple[int, str]:
    """Season and its starting year. Rabi runs November to March."""
    if 6 <= d.month <= 10:
        return d.year, "kharif"
    if d.month in (4, 5):
        return d.year, "zaid"
    return (d.year if d.month >= 11 else d.year - 1), "rabi"


@r.get("/summary")
def summary(year: int | None = None, season: str | None = None, c: Ctx = Depends(need("view")),
            db: Session = Depends(get_db)):
    y, s = season_of(date.today())
    y, s = year or y, season or s
    q = (select(CropSurvey.origin, Crop.code, Crop.name_en, Crop.name_hi, func.count(), func.sum(CropSurvey.area_ha),
                func.count(CropSurvey.verified_by), func.bool_or(CropSurvey.is_synthetic))
         .join(Parcel, Parcel.id == CropSurvey.parcel_id).join(Crop, Crop.id == CropSurvey.crop_id)
         .where(CropSurvey.year == y, CropSurvey.season == s))
    q = scoped(q, Parcel, c).group_by(CropSurvey.origin, Crop.code, Crop.name_en, Crop.name_hi).order_by(Crop.code)
    rows = [dict(zip(("origin", "crop", "name_en", "name_hi", "parcels", "area_ha", "verified", "is_synthetic"), x))
            for x in db.execute(q)]
    m = db.scalar(select(ModelVersion).where(ModelVersion.use_case == "crop_classification")
                  .order_by(ModelVersion.id.desc()).limit(1))
    return {"year": y, "season": s, "rows": rows, "model": m and row(m)}


@r.get("/mismatches")
def mismatches(year: int | None = None, season: str | None = None, limit: int = 50, offset: int = 0,
               c: Ctx = Depends(need("land.view", "crop.verify")), db: Session = Depends(get_db)):
    """Parcels where the crop survey, satellite class and irrigated-area record disagree."""
    y, s = season_of(date.today())
    minc = get_setting(db, "crop")["min_confidence"]
    p = {"y": year or y, "s": season or s, "p": c.unit_path + "%", "minc": minc, "lim": min(limit, 500), "off": offset}
    base = """from parcel p join irrigation_unit u on u.id=p.unit_id
        join crop_survey d on d.parcel_id=p.id and d.origin='dcs' and d.year=:y and d.season=:s
        left join crop_survey sat on sat.parcel_id=p.id and sat.origin='satellite' and sat.year=:y and sat.season=:s
        left join crop_survey irr on irr.parcel_id=p.id and irr.origin='irrigated_record' and irr.year=:y and irr.season=:s
        left join crop_survey f on f.parcel_id=p.id and f.origin='field' and f.year=:y and f.season=:s
        where u.path like :p and f.id is null and ((sat.crop_id <> d.crop_id) or (irr.crop_id <> d.crop_id)
          or (irr.irrigated is not null and d.irrigated is not null and irr.irrigated <> d.irrigated))"""
    total = db.execute(text("select count(*) " + base), {k: p[k] for k in ("y", "s", "p")}).scalar()
    rows = db.execute(text("""select p.id parcel_id, p.khasra_no, (select code from crop where id=d.crop_id) survey,
        (select code from crop where id=sat.crop_id) satellite, sat.confidence,
        coalesce(sat.confidence,0) < :minc as low_confidence,
        (select code from crop where id=irr.crop_id) irrigated_record, d.irrigated survey_irrigated,
        irr.irrigated record_irrigated, d.is_synthetic """ + base + " order by p.id limit :lim offset :off"), p)
    return {"total": total, "min_confidence": minc, "rows": [dict(x) for x in rows.mappings()]}


class Verify(BaseModel):
    parcel_id: int
    year: int = Field(ge=2000, le=2100)
    season: str = Field(pattern="^(kharif|rabi|zaid)$")
    crop_code: str
    area_ha: float = Field(gt=0, le=1000)
    sowing_date: date | None = None
    irrigated: bool
    lat: float | None = None
    lon: float | None = None


@r.post("/verify")
def verify(b: Verify, c: Ctx = Depends(need("crop.verify")), db: Session = Depends(get_db)):
    p = fetch(db, Parcel, b.parcel_id, c)
    crop = db.scalar(select(Crop).where(Crop.code == b.crop_code))
    if not crop:
        raise HTTPException(422, "Unknown crop")
    if b.area_ha > p.record_area_ha * 1.1:
        raise HTTPException(422, f"Area is larger than the parcel ({p.record_area_ha} ha)")
    x = db.scalar(select(CropSurvey).where(CropSurvey.parcel_id == p.id, CropSurvey.year == b.year,
                                           CropSurvey.season == b.season, CropSurvey.origin == "field"))
    if not x:
        x = CropSurvey(parcel_id=p.id, year=b.year, season=b.season, origin="field")
        db.add(x)
    x.crop_id, x.area_ha, x.sowing_date, x.irrigated = crop.id, b.area_ha, b.sowing_date, b.irrigated
    x.lat, x.lon, x.verified_by, x.source, x.quality_status = b.lat, b.lon, c.user.username, "field verification", "good"
    audit(db, c.user.username, "crop_verified", f"parcel:{p.id}", crop=b.crop_code, area_ha=b.area_ha)
    db.commit()
    return {"ok": True}


@r.get("/crops")
def crops(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    k = defaultdict(list)
    for x in db.scalars(select(CropCoefficient).order_by(CropCoefficient.day_from)):
        k[x.crop_id].append(row(x))
    return [{**row(x), "kc": k[x.id]} for x in db.scalars(select(Crop).order_by(Crop.code))]


class Kc(BaseModel):
    kc_start: float = Field(ge=0, le=2)
    kc_end: float = Field(ge=0, le=2)
    day_from: int = Field(ge=0, le=500)
    day_to: int = Field(ge=1, le=500)


@r.put("/kc/{id_}")
def edit_kc(id_: int, b: Kc, c: Ctx = Depends(need("admin", "model.approve")), db: Session = Depends(get_db)):
    x = db.get(CropCoefficient, id_)
    if not x:
        raise HTTPException(404)
    if b.day_to <= b.day_from:
        raise HTTPException(422, "The stage must end after it starts")
    others = db.scalars(select(CropCoefficient).where(CropCoefficient.crop_id == x.crop_id, CropCoefficient.id != id_))
    if any(b.day_from <= o.day_to and b.day_to >= o.day_from for o in others):
        raise HTTPException(422, "Stage days overlap another stage of this crop")
    old = row(x)
    for k, v in b.model_dump().items():
        setattr(x, k, v)
    x.source = f"edited by {c.user.username}"
    audit(db, c.user.username, "kc_changed", f"kc:{id_}", old=old, new=b.model_dump())
    db.commit()
    return {"ok": True}


# ---------- demand ----------
def weather_series(db: Session, days: list[date]) -> tuple[dict, dict, dict]:
    """Observed ETo and rain where available, otherwise the mean of the same calendar days in past years."""
    obs = {w.obs_date: w for w in db.scalars(select(Weather).where(Weather.obs_date.in_(days)))}
    eto, rain, basis = {}, {}, defaultdict(int)
    for d in days:
        if d in obs:
            eto[d], m = daily_eto(obs[d])
            rain[d] = obs[d].rain_mm
            basis[m] += 1
            continue
        near = [d.replace(year=y, day=min(d.day, 28)) + timedelta(days=k) for y in range(d.year - 5, d.year + 1)
                for k in (-3, 0, 3)]
        past = db.scalars(select(Weather).where(Weather.obs_date.in_([x for x in near if x < d]))).all()
        if not past:
            raise HTTPException(422, f"No weather records near {d}. Import weather first.")
        eto[d] = sum(daily_eto(w)[0] for w in past) / len(past)
        rain[d] = sum(w.rain_mm for w in past) / len(past)
        basis["climatology"] += 1
    return eto, rain, dict(basis)


def crop_areas(db: Session, unit: IrrigationUnit, on: date):
    """Area by outlet, crop and sowing date. A field verification replaces the survey for its parcel."""
    y, s = season_of(on)
    return db.execute(text("""
        select o.id outlet_id, o.unit_id, x.crop_id, coalesce(x.sowing_date, :def) sowing, sum(least(x.area_ha, pc.area_ha)) ha,
               bool_or(x.is_synthetic) syn
        from (select distinct on (parcel_id) * from crop_survey where year=:y and season=:s
              and origin in ('field','dcs') order by parcel_id, (origin='field') desc) x
        join parcel_command pc on pc.parcel_id=x.parcel_id join outlet o on o.id=pc.outlet_id
        join irrigation_unit u on u.id=o.unit_id
        where u.path like :p and coalesce(x.irrigated, true) group by 1,2,3,4"""),
        {"y": y, "s": s, "p": unit.path + "%",
         "def": {"rabi": date(y, 11, 15), "kharif": date(y, 7, 1), "zaid": date(y, 4, 1)}[s]}).mappings().all()


def compute_demand(db: Session, unit: IrrigationUnit, start: date, days: int, p: DemandParams, username: str) -> DemandRun:
    dl = [start + timedelta(days=i) for i in range(days)]
    eto, rain, basis = weather_series(db, dl)
    crops_ = {x.id: x for x in db.scalars(select(Crop))}
    stages = defaultdict(list)
    for k in db.scalars(select(CropCoefficient).order_by(CropCoefficient.day_from)):
        stages[k.crop_id].append(k)
    areas = crop_areas(db, unit, start)
    if not areas:
        raise HTTPException(422, "No crop survey for this season in this unit. Import the crop survey first.")
    run = DemandRun(unit_id=unit.id, period_start=start, days=days, created_by=username, source="calculation",
                    quality_status="good", is_synthetic=any(a["syn"] for a in areas),
                    params={**p.dict(), "weather_basis": basis, "season": season_of(start)[1],
                            "daily_eto_mm": {d.isoformat(): round(v, 3) for d, v in eto.items()},
                            "daily_rain_mm": {d.isoformat(): round(v, 2) for d, v in rain.items()}})
    db.add(run)
    db.flush()
    acc = {}
    cache = {}
    for a in areas:
        ck = (a["crop_id"], a["sowing"])
        if ck not in cache:
            cache[ck] = crop_period(stages[a["crop_id"]], a["sowing"], dl, eto, rain, crops_[a["crop_id"]].is_paddy, p)
        q = cache[ck]
        if q is None:
            continue
        k = acc.setdefault((a["outlet_id"], a["crop_id"]), {"unit": a["unit_id"], "ha": 0, "etc": 0, "net": 0, "gross": 0,
                                                          "out": 0, "parts": []})
        ha = a["ha"]
        k["ha"] += ha
        for t, f in (("etc", "etc_mm"), ("net", "net_mm"), ("gross", "gross_mm"), ("out", "at_outlet_mm")):
            k[t] += q[f] * ha
        k["parts"].append((ha, q["stage"], {**q["inputs"], "sowing_date": a["sowing"].isoformat(), "area_ha": round(ha, 3)}))
    for (oid, cid), k in acc.items():
        ha = k["ha"]
        k["parts"].sort(key=lambda t: -t[0])
        db.add(DemandResult(run_id=run.id, outlet_id=oid, crop_id=cid, unit_id=k["unit"], area_ha=ha,
                            stage=k["parts"][0][1], etc_mm=k["etc"] / ha, net_mm=k["net"] / ha, gross_mm=k["gross"] / ha,
                            gross_m3=mm_ha_to_m3(k["gross"] / ha, ha), at_outlet_m3=mm_ha_to_m3(k["out"] / ha, ha),
                            inputs={"parts": [x[2] for x in k["parts"]]}, source="calculation", quality_status="good",
                            is_synthetic=run.is_synthetic))
    db.flush()
    return run


class RunIn(BaseModel):
    unit_id: int | None = None
    period_start: date
    days: int = Field(10, ge=1, le=31)
    conveyance: float = Field(0.75, gt=0, le=1)
    distribution: float = Field(0.85, gt=0, le=1)
    application: float = Field(0.70, gt=0, le=1)
    rain_fraction: float = Field(0.8, ge=0, le=1)
    soil_moisture_mm: float = Field(0, ge=0, le=300)
    groundwater_mm: float = Field(0, ge=0, le=100)


@r.post("/demand-runs")
def create_run(b: RunIn, c: Ctx = Depends(need("demand.run")), db: Session = Depends(get_db)):
    unit = in_scope(db, b.unit_id, c)
    p = DemandParams(**b.model_dump(exclude={"unit_id", "period_start", "days"}))
    run = compute_demand(db, unit, b.period_start, b.days, p, c.user.username)
    audit(db, c.user.username, "demand_run", f"run:{run.id}", unit=unit.code, start=b.period_start)
    db.commit()
    return {"id": run.id}


@r.get("/demand-runs")
def runs(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    total, rows = page(db, scoped(select(DemandRun), DemandRun, c).order_by(DemandRun.id.desc()), 30, 0)
    return [row(x, "params") for x in rows]


LEVELS = {
    "outlet": ("o.code", "o.code"),
    "canal": ("r.canal_code", "min(r.name_en)"),
    "distributary": ("split_part(r.canal_code, '.', 1)", "split_part(r.canal_code, '.', 1)"),
    "unit": ("u.code", "min(u.name_en)"),
    "crop": ("c.code", "min(c.name_en)"),
}


@r.get("/demand-runs/{id_}")
def run_detail(id_: int, level: str = "canal", c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    run = fetch(db, DemandRun, id_, c)
    if level not in LEVELS:
        raise HTTPException(422, "Unknown level")
    key, label = LEVELS[level]
    grp = "1" if level != "outlet" else "1, o.code"
    rows = db.execute(text(f"""select {key} code, {label} label, sum(d.area_ha) area_ha,
        sum(d.etc_mm*d.area_ha)/sum(d.area_ha) etc_mm, sum(d.net_mm*d.area_ha)/sum(d.area_ha) net_mm,
        sum(d.gross_mm*d.area_ha)/sum(d.area_ha) gross_mm, sum(d.gross_m3) gross_m3
        from demand_result d join outlet o on o.id=d.outlet_id join canal_reach r on r.id=o.reach_id
        join irrigation_unit u on u.id=d.unit_id join crop c on c.id=d.crop_id
        where d.run_id=:r and u.path like :p group by {grp} order by 1"""),
                      {"r": id_, "p": c.unit_path + "%"}).mappings().all()
    out = [{**x, "cusec": m3_per_day_to_cusec(x["gross_m3"] / run.days)} for x in rows]
    tot = sum(x["gross_m3"] for x in out)
    return {"run": row(run), "level": level, "rows": out,
            "total": {"area_ha": sum(x["area_ha"] for x in out), "gross_m3": tot,
                      "cusec": m3_per_day_to_cusec(tot / run.days)}}


@r.get("/demand-runs/{id_}/inputs")
def run_inputs(id_: int, outlet: str, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    fetch(db, DemandRun, id_, c)
    rows = db.execute(scoped(select(DemandResult, Crop.code).join(Crop, Crop.id == DemandResult.crop_id)
                             .join(Outlet, Outlet.id == DemandResult.outlet_id)
                             .where(DemandResult.run_id == id_, Outlet.code == outlet), DemandResult, c)).all()
    return [{**row(x), "crop": k} for x, k in rows]


@r.get("/seasonal")
def seasonal(unit_id: int | None = None, year: int | None = None, season: str | None = None,
             c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """Seasonal requirement in 10-day blocks, on observed weather or climatology."""
    unit = in_scope(db, unit_id, c)
    y0, s0 = season_of(date.today())
    y, s = year or y0, season or s0
    start = {"rabi": date(y, 11, 1), "kharif": date(y, 6, 1), "zaid": date(y, 4, 1)}[s]
    n = {"rabi": 15, "kharif": 15, "zaid": 6}[s]
    days = [start + timedelta(days=i) for i in range(n * 10)]
    eto, rain, basis = weather_series(db, days)
    crops_ = {x.id: x for x in db.scalars(select(Crop))}
    stages = defaultdict(list)
    for k in db.scalars(select(CropCoefficient).order_by(CropCoefficient.day_from)):
        stages[k.crop_id].append(k)
    tot = defaultdict(float)
    for a in crop_areas(db, unit, start if s != "rabi" else date(y, 11, 15)):
        tot[(a["crop_id"], a["sowing"])] += a["ha"]
    p, blocks = DemandParams(), []
    for b in range(n):
        dl = days[b * 10:(b + 1) * 10]
        vol = 0.0
        for (cid, sow), ha in tot.items():
            q = crop_period(stages[cid], sow, dl, eto, rain, crops_[cid].is_paddy, p)
            vol += mm_ha_to_m3(q["gross_mm"], ha) if q else 0
        blocks.append({"start": dl[0].isoformat(), "gross_m3": round(vol), "cusec": round(m3_per_day_to_cusec(vol / 10), 1)})
    return {"season": s, "year": y, "blocks": blocks, "total_m3": sum(b["gross_m3"] for b in blocks),
            "area_ha": round(sum(tot.values()), 1), "params": p.dict(), "weather_basis": basis}
