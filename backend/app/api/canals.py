"""Module A, canals: network, status, tracing, gauges and inspections."""
import base64
import secrets
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..config import settings
from ..engine.network import Network
from ..models import CanalReach, GaugeReading, Inspection, Outlet, Roster, Structure
from .common import Ctx, Depends, Session, audit, date, datetime, fetch, get_db, get_setting, need, now, row, scoped, select

r = APIRouter(prefix="/canals", tags=["canals"])


def supply_state(q, design, op_status, is_tail, th) -> str:
    """One status per reach, most serious first."""
    if op_status in ("breach", "closed", "silted"):
        return op_status
    if q is None:
        return "no_data"
    ratio = q / design if design else 0
    if ratio < th["tail_fed_ratio"] and is_tail:
        return "tail_short"
    return "short" if ratio < th["short_ratio"] else "ok"


def latest(db: Session, on: date | None = None):
    """Latest reading per reach on or before a date, no older than 7 days."""
    ref = on or date.today()
    q = (select(GaugeReading).where(GaugeReading.reading_date <= ref, GaugeReading.reading_date > ref - timedelta(days=7))
         .distinct(GaugeReading.reach_id).order_by(GaugeReading.reach_id, GaugeReading.reading_date.desc()))
    return {g.reach_id: g for g in db.scalars(q)}


def resting(db: Session, readings: dict, reaches) -> set[str]:
    """Canals with no flow at the head and no open turn in the roster: closed by rotation, not short of water."""
    heads = {}
    for x in reaches:
        if x.canal_code not in heads or x.ch_from_km < heads[x.canal_code].ch_from_km:
            heads[x.canal_code] = x
    idle = {k: readings[x.id].reading_date for k, x in heads.items()
            if x.id in readings and readings[x.id].q_head_cumec < 0.05 * x.design_discharge_cumec}
    due = {(a, b) for a, b in db.execute(select(Roster.canal_code, Roster.roster_date).where(
        Roster.canal_code.in_(idle), Roster.is_open))}
    return {k for k, d in idle.items() if (k, d) not in due}


def reach_table(db: Session, c: Ctx, on: date | None = None) -> list[dict]:
    th, g = get_setting(db, "canal_status"), latest(db, on)
    out = []
    rows = db.scalars(scoped(select(CanalReach), CanalReach, c).order_by(CanalReach.canal_code, CanalReach.ch_from_km)).all()
    rest = resting(db, g, rows)
    for x in rows:
        q = g.get(x.id)
        state = supply_state(q and q.q_head_cumec, x.design_discharge_cumec, x.op_status, x.is_tail, th)
        if x.canal_code in rest and state in ("short", "tail_short"):
            state = "closed"
        out.append({**row(x), "q_head": q and q.q_head_cumec, "q_tail": q and q.q_tail_cumec,
                    "reading_date": q and q.reading_date.isoformat(),
                    "state": state})
    return out


@r.get("/reaches")
def reaches(on: date | None = None, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    return reach_table(db, c, on)


@r.get("/reaches/{id_}")
def reach(id_: int, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    x = fetch(db, CanalReach, id_, c)
    readings = db.scalars(select(GaugeReading).where(GaugeReading.reach_id == id_)
                          .order_by(GaugeReading.reading_date.desc()).limit(60)).all()
    return {"reach": row(x), "readings": [row(g) for g in reversed(readings)],
            "outlets": [row(o) for o in db.scalars(select(Outlet).where(Outlet.reach_id == id_))],
            "structures": [row(s) for s in db.scalars(select(Structure).where(Structure.reach_id == id_))],
            "inspections": [row(i) for i in db.scalars(select(Inspection).where(Inspection.reach_id == id_)
                                                       .order_by(Inspection.inspected_at.desc()).limit(20))]}


@r.get("/reaches/{id_}/trace")
def trace(id_: int, direction: str = Query(pattern="^(upstream|downstream)$"), c: Ctx = Depends(need("view")),
          db: Session = Depends(get_db)):
    fetch(db, CanalReach, id_, c)
    net = Network(db.execute(select(CanalReach.id, CanalReach.from_node_id, CanalReach.to_node_id)).all())
    ids = net.upstream(id_) if direction == "upstream" else net.downstream(id_)
    seen = db.scalars(scoped(select(CanalReach).where(CanalReach.id.in_(ids)), CanalReach, c)
                      .order_by(CanalReach.canal_code, CanalReach.ch_from_km)).all()
    return {"direction": direction, "reaches": [{"id": x.id, "code": x.code} for x in seen],
            "outside_jurisdiction": len(ids) - len(seen),
            "length_km": round(sum(x.ch_to_km - x.ch_from_km for x in seen), 2)}


class Gauge(BaseModel):
    reach_id: int
    reading_date: date
    q_head_cumec: float = Field(ge=0, le=1000)
    q_tail_cumec: float | None = Field(None, ge=0, le=1000)
    level_m: float | None = Field(None, ge=0, le=20)


@r.post("/gauges")
def add_gauge(b: Gauge, c: Ctx = Depends(need("gauge.write")), db: Session = Depends(get_db)):
    x = fetch(db, CanalReach, b.reach_id, c)
    if b.reading_date > date.today():
        raise HTTPException(422, "Reading date is in the future")
    warn = []
    if b.q_head_cumec > 1.2 * x.design_discharge_cumec:
        warn.append("Discharge is more than 120% of design; check the reading")
    if b.q_tail_cumec is not None and b.q_tail_cumec > b.q_head_cumec:
        warn.append("Tail discharge is higher than head discharge")
    g = db.scalar(select(GaugeReading).where(GaugeReading.reach_id == b.reach_id,
                                             GaugeReading.reading_date == b.reading_date))
    old = row(g) if g else None
    if g is None:
        g = GaugeReading(reach_id=b.reach_id, reading_date=b.reading_date)
        db.add(g)
    g.q_head_cumec, g.q_tail_cumec, g.level_m = b.q_head_cumec, b.q_tail_cumec, b.level_m
    g.entered_by, g.source, g.is_synthetic, g.recorded_at = c.user.username, "manual entry", False, now()
    g.quality_status = "suspect" if warn else "good"
    audit(db, c.user.username, "gauge_saved", x.code, date=b.reading_date, new=b.model_dump(), old=old)
    db.commit()
    return {"ok": True, "warnings": warn}


class InspectionIn(BaseModel):
    client_uuid: str = Field(min_length=8, max_length=40)
    reach_id: int
    inspected_at: datetime
    condition: str = Field(pattern="^(good|fair|poor)$")
    op_status: str = Field(pattern="^(running|closed|breach|silted)$")
    notes: str = Field("", max_length=2000)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    photo_base64: str | None = Field(None, max_length=8_000_000)


@r.post("/inspections")
def add_inspection(b: InspectionIn, c: Ctx = Depends(need("inspect.write")), db: Session = Depends(get_db)):
    x = fetch(db, CanalReach, b.reach_id, c)
    if db.scalar(select(Inspection.id).where(Inspection.client_uuid == b.client_uuid)):
        return {"ok": True, "duplicate": True}
    name = None
    if b.photo_base64:
        try:
            raw = base64.b64decode(b.photo_base64.split(",")[-1], validate=True)
        except ValueError:
            raise HTTPException(422, "Photo could not be read")
        ext = "jpg" if raw[:3] == b"\xff\xd8\xff" else "png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else None
        if ext is None:
            raise HTTPException(422, "Photo must be JPEG or PNG")
        folder = settings().data_dir / "photos"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{secrets.token_hex(12)}.{ext}"
        (folder / name).write_bytes(raw)
    db.add(Inspection(client_uuid=b.client_uuid, reach_id=x.id, inspected_at=b.inspected_at, condition=b.condition,
                      op_status=b.op_status, notes=b.notes, lat=b.lat, lon=b.lon, photo_file=name,
                      inspected_by=c.user.username, source="field form", quality_status="good"))
    newest = db.scalar(select(Inspection.inspected_at).where(Inspection.reach_id == x.id)
                       .order_by(Inspection.inspected_at.desc()).limit(1))
    if newest is None or b.inspected_at >= newest:
        x.condition, x.op_status = b.condition, b.op_status
    audit(db, c.user.username, "inspection_saved", x.code, condition=b.condition, op_status=b.op_status)
    db.commit()
    return {"ok": True}


@r.get("/inspections/{id_}/photo")
def photo(id_: int, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    i = db.get(Inspection, id_)
    if not i or not i.photo_file:
        raise HTTPException(404, "No photo")
    fetch(db, CanalReach, i.reach_id, c)
    return Response((settings().data_dir / "photos" / i.photo_file).read_bytes(),
                    media_type="image/png" if i.photo_file.endswith("png") else "image/jpeg")


TILE_LAYERS = {
    # name: (table, geometry column, columns, minimum zoom, permission)
    "reaches": ("canal_reach", "geom", "id, code, canal_type, is_tail", 0, "view"),
    "outlets": ("outlet", "geom", "id, code, cca_ha", 10, "view"),
    "commands": ("outlet", "command_geom", "id, code", 9, "view"),
    "structures": ("structure", "geom", "id, code, kind, name", 9, "view"),
    "wells": ("observation_well", "geom", "id, code", 0, "view"),
    "parcels": ("parcel", "geom", "id, khasra_no, record_area_ha", 12, "land.view"),
    "sites": ("scada_site", "geom", "id, code, name, kind, stage", 0, "view"),
}


@r.get("/tiles/{layer}/{z}/{x}/{y}.mvt")
def tile(layer: str, z: int, x: int, y: int, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    if layer not in TILE_LAYERS or not (0 <= z <= 22 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404)
    table, geom, cols, zmin, perm = TILE_LAYERS[layer]
    if perm not in c.perms:
        raise HTTPException(403, "Your role does not allow this")
    body = b""
    if z >= zmin:
        cols = ", ".join("t." + k.strip() for k in cols.split(","))
        extra = "and t.valid_to is null" if layer == "parcels" else ""
        # table and column names come from the constant above, never from the request
        body = db.execute(text(f"""
            with b as (select st_tileenvelope(:z,:x,:y) e), m as (
              select {cols}, st_asmvtgeom(st_transform(t.{geom},3857), b.e) g
              from {table} t join irrigation_unit u on u.id = t.unit_id, b
              where t.{geom} && st_transform(b.e, 4326) and u.path like :p {extra})
            select st_asmvt(m, '{layer}', 4096, 'g') from m"""),
                          {"z": z, "x": x, "y": y, "p": c.unit_path + "%"}).scalar()
    return Response(bytes(body or b""), media_type="application/vnd.mapbox-vector-tile",
                    headers={"Cache-Control": "private, max-age=300"})


@r.get("/extent")
def extent(c: Ctx = Depends(need("view", "wua")), db: Session = Depends(get_db)):
    b = db.execute(text("""select st_xmin(e), st_ymin(e), st_xmax(e), st_ymax(e) from (
        select st_extent(geom) e from canal_reach t join irrigation_unit u on u.id=t.unit_id where u.path like :p) s"""),
                   {"p": c.unit_path + "%"}).one()
    return {"bounds": list(b) if b[0] is not None else None}
