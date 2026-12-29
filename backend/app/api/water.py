"""Module A, water table: wells, trends, interpolated surfaces and conjunctive use."""
from collections import defaultdict

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from pyproj import Transformer
from sqlalchemy import func, text

from ..engine.kriging import interpolate
from ..engine.trends import mann_kendall
from ..models import AdminUnit, BlockAssessment, ObservationWell, WaterLevel
from .canals import reach_table
from .common import Ctx, Depends, Session, fetch, get_db, get_setting, need, row, scoped, select

r = APIRouter(prefix="/water", tags=["water table"])


def utm_epsg(lon: float) -> int:
    return 32643 if lon < 78 else 32644  # Uttar Pradesh lies in zones 43N and 44N


def wells_table(db: Session, c: Ctx) -> list[dict]:
    th = get_setting(db, "groundwater")
    ws = db.execute(scoped(select(ObservationWell, func.st_x(ObservationWell.geom), func.st_y(ObservationWell.geom)),
                           ObservationWell, c).order_by(ObservationWell.code)).all()
    lv = defaultdict(list)
    for w in db.scalars(select(WaterLevel).where(WaterLevel.well_id.in_([x[0].id for x in ws]))
                        .order_by(WaterLevel.measured_on)):
        lv[w.well_id].append(w)
    blocks = {b.id: b for b in db.scalars(select(AdminUnit).where(AdminUnit.level == "block"))}
    out = []
    for w, lon, lat in ws:
        pre = [x for x in lv[w.id] if x.season == "pre_monsoon"]
        post = [x for x in lv[w.id] if x.season == "post_monsoon"]
        t = mann_kendall([x.measured_on.year for x in pre], [x.depth_mbgl for x in pre], th["alpha"])
        flags = []
        shallow = min([x[-1].depth_mbgl for x in (pre, post) if x], default=None)
        if shallow is not None and shallow < th["waterlogged_m"]:
            flags.append("waterlogged")
        elif shallow is not None and shallow < th["waterlogging_risk_m"]:
            flags.append("waterlogging_risk")
        if t["trend"] == "falling" and t["slope"] >= th["falling_m_per_year"]:
            flags.append("falling")
        b = blocks.get(w.block_id)
        out.append({"id": w.id, "code": w.code, "kind": w.kind, "lon": lon, "lat": lat, "unit_id": w.unit_id,
                    "block_id": w.block_id, "block_en": b and b.name_en, "block_hi": b and b.name_hi,
                    "pre_latest": pre[-1].depth_mbgl if pre else None, "pre_year": pre[-1].measured_on.year if pre else None,
                    "post_latest": post[-1].depth_mbgl if post else None, "trend": t, "flags": flags,
                    "is_synthetic": w.is_synthetic})
    return out


@r.get("/wells")
def wells(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    return wells_table(db, c)


@r.get("/wells/{id_}")
def well(id_: int, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    w = fetch(db, ObservationWell, id_, c)
    lv = db.scalars(select(WaterLevel).where(WaterLevel.well_id == id_).order_by(WaterLevel.measured_on))
    return {"well": row(w), "levels": [row(x) for x in lv]}


@r.get("/blocks")
def blocks(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """Official category as uploaded. It is shown as published and is never calculated here."""
    ids = {w["block_id"] for w in wells_table(db, c)}
    out = []
    for b in db.scalars(select(AdminUnit).where(AdminUnit.id.in_(ids)).order_by(AdminUnit.name_en)):
        a = db.scalar(select(BlockAssessment).where(BlockAssessment.block_id == b.id)
                      .order_by(BlockAssessment.assessment_year.desc()).limit(1))
        out.append({"id": b.id, "name_en": b.name_en, "name_hi": b.name_hi, "category": a and a.category,
                    "assessment_year": a and a.assessment_year, "source": a and a.source,
                    "is_synthetic": bool(a and a.is_synthetic)})
    return out


@r.get("/surface")
def surface(kind: str = Query("depth", pattern="^(depth|change)$"), season: str = Query("pre_monsoon"),
            year: int | None = None, base_year: int | None = None, c: Ctx = Depends(need("view")),
            db: Session = Depends(get_db)):
    th = get_setting(db, "groundwater")
    q = scoped(select(ObservationWell.id, func.st_x(ObservationWell.geom), func.st_y(ObservationWell.geom),
                      func.extract("year", WaterLevel.measured_on), WaterLevel.depth_mbgl, WaterLevel.is_synthetic)
               .join(WaterLevel, WaterLevel.well_id == ObservationWell.id).where(WaterLevel.season == season),
               ObservationWell, c)
    data, pos, syn = defaultdict(dict), {}, False
    for i, lon, lat, y, d, s in db.execute(q):
        data[int(y)][i], pos[i] = d, (lon, lat)
        syn |= s
    if not data:
        raise HTTPException(404, "No water level readings for this season")
    year = year or max(data)
    if year not in data:
        raise HTTPException(404, f"No readings for {year}")
    if kind == "change":
        base_year = base_year or min(data)
        ids = sorted(set(data[year]) & set(data.get(base_year, {})))
        vals = [data[year][i] - data[base_year][i] for i in ids]
    else:
        base_year = None
        ids = sorted(data[year])
        vals = [data[year][i] for i in ids]
    if len(ids) < 3:
        raise HTTPException(422, "At least 3 wells are needed for a map")
    lon0 = float(np.mean([pos[i][0] for i in ids]))
    tr = Transformer.from_crs(4326, utm_epsg(lon0), always_xy=True)
    xy = np.array([tr.transform(*pos[i]) for i in ids])
    pad, n = 2000, 42
    lo, hi = xy.min(0) - pad, xy.max(0) + pad
    step = max((hi - lo).max() / n, 100)
    gx, gy = np.arange(lo[0], hi[0], step), np.arange(lo[1], hi[1], step)
    xx, yy = np.meshgrid(gx, gy)
    est, se, mask, info = interpolate(xy, vals, np.c_[xx.ravel(), yy.ravel()], th["max_well_distance_m"], th["min_wells"])
    feats, h = [], step / 2
    for k in np.flatnonzero(mask):
        x, y = xx.ravel()[k], yy.ravel()[k]
        ring = [tr.transform(a, b, direction="INVERSE") for a, b in
                ((x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h), (x - h, y - h))]
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[round(a, 6), round(b, 6)] for a, b in ring]]},
                      "properties": {"v": round(float(est[k]), 2), "se": None if se is None else round(float(se[k]), 2)}})
    return {"kind": kind, "season": season, "year": year, "base_year": base_year, "years": sorted(data), "info": info,
            "masked_share": round(1 - len(feats) / len(mask), 3), "is_synthetic": syn, "range": [min(vals), max(vals)],
            "geojson": {"type": "FeatureCollection", "features": feats}}


@r.get("/conjunctive")
def conjunctive(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """Compare canal supply with the water table around each distributary system."""
    near = db.execute(text("""
        select w.id, (select r.canal_code from canal_reach r where r.canal_type in ('distributary','minor')
                      order by r.geom <-> w.geom limit 1)
        from observation_well w join irrigation_unit u on u.id=w.unit_id where u.path like :p"""), {"p": c.unit_path + "%"}).all()
    canal_of, groups = dict(near), defaultdict(list)
    for w in wells_table(db, c):
        groups[canal_of[w["id"]]].append(w)
    ratio = defaultdict(list)
    for x in reach_table(db, c):
        if x["q_head"] is not None:
            ratio[x["canal_code"]].append(x["q_head"] / x["design_discharge_cumec"])
    out = []
    for code, ws in sorted(groups.items()):
        falling = sum("falling" in w["flags"] for w in ws)
        wet = sum(any(f.startswith("waterlog") for f in w["flags"]) for w in ws)
        if falling > wet:
            a = "canal_first"
        elif wet > falling:
            a = "groundwater_first"
        else:
            a = "balanced"
        out.append({"canal_code": code, "wells": len(ws), "falling": falling, "waterlogging": wet,
                    "mean_depth": round(float(np.mean([w["pre_latest"] for w in ws if w["pre_latest"] is not None] or [0])), 2),
                    "supply_ratio": round(float(np.mean(ratio[code])), 2) if ratio[code] else None, "advice": a})
    return out
