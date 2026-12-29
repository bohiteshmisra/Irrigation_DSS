"""Module B: parcels linked to outlet commands. This module is not a legal record of title."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..engine.hindi import krutidev_to_unicode, transliterate
from ..models import (AdminUnit, AreaUnit, Landholder, Outlet, Parcel, ParcelCommand, ParcelHistory, ReviewItem)
from .common import (Ctx, Depends, Session, audit, date, fetch, get_db, get_setting, need, page, row, scoped, select)

r = APIRouter(prefix="/land", tags=["land"])
DISCLAIMER = {"en": "This portal is not a legal record of title. Refer to the official record of rights.",
              "hi": "यह पोर्टल स्वामित्व का विधिक अभिलेख नहीं है। कृपया आधिकारिक अधिकार अभिलेख देखें।"}


def mask(s: str | None) -> str | None:
    return None if s is None else " ".join(w[0] + "•••" for w in s.split())


def link_parcels(db: Session, parcel_ids: list[int] | None = None) -> dict:
    """Overlay parcels on outlet commands, set the main outlet and section, and queue differences for review."""
    tol = get_setting(db, "land")
    ids = {"ids": parcel_ids, "all": parcel_ids is None}
    flt = "(:all or p.id = any(cast(:ids as bigint[])))"
    db.execute(text(f"delete from parcel_command pc using parcel p where p.id=pc.parcel_id and {flt}"), ids)
    db.execute(text(f"""update parcel p set map_area_ha = st_area(p.geom::geography)/10000
                        where p.geom is not null and {flt}"""), ids)
    db.execute(text(f"""
        insert into parcel_command (parcel_id, outlet_id, area_ha)
        select p.id, o.id, st_area(st_intersection(p.geom, o.command_geom)::geography)/10000
        from parcel p join outlet o on p.geom && o.command_geom and st_intersects(p.geom, o.command_geom)
        where p.valid_to is null and {flt}
          and st_area(st_intersection(p.geom, o.command_geom)::geography) > 100"""), ids)
    db.execute(text(f"""
        update parcel p set outlet_id = b.outlet_id, unit_id = b.unit_id from (
          select distinct on (pc.parcel_id) pc.parcel_id, o.id outlet_id, o.unit_id
          from parcel_command pc join outlet o on o.id = pc.outlet_id order by pc.parcel_id, pc.area_ha desc) b
        where b.parcel_id = p.id and {flt}"""), ids)
    # parcels outside every command still need an owner section: take it from the village mapping
    db.execute(text(f"""
        update parcel p set unit_id = m.irrigation_unit_id from (
          select distinct on (admin_unit_id) admin_unit_id, irrigation_unit_id from unit_admin_map
          order by admin_unit_id, irrigation_unit_id) m
        where m.admin_unit_id = p.village_id and p.unit_id is null and {flt}"""), ids)
    db.execute(text(f"""delete from review_item ri using parcel p where p.id=ri.parcel_id and ri.status='open'
                        and ri.kind in ('area_mismatch','no_outlet') and {flt}"""), ids)
    db.execute(text(f"""
        insert into review_item (kind, parcel_id, unit_id, detail, status, source, quality_status, is_synthetic)
        select 'area_mismatch', p.id, p.unit_id, jsonb_build_object('record_ha', p.record_area_ha,
          'map_ha', round(p.map_area_ha::numeric,4),
          'variance_pct', round((100*(p.map_area_ha-p.record_area_ha)/p.record_area_ha)::numeric,1)),
          'open', 'parcel linking', 'good', p.is_synthetic
        from parcel p where p.valid_to is null and p.map_area_ha is not null and p.record_area_ha > 0 and {flt}
          and abs(p.map_area_ha-p.record_area_ha)/p.record_area_ha*100 > :tol
          and not exists (select 1 from review_item x where x.parcel_id=p.id and x.kind='area_mismatch')"""),
               {**ids, "tol": tol["area_tolerance_pct"]})
    db.execute(text(f"""
        insert into review_item (kind, parcel_id, unit_id, detail, status, source, quality_status, is_synthetic)
        select 'no_outlet', p.id, p.unit_id, '{{}}'::jsonb, 'open', 'parcel linking', 'good', p.is_synthetic
        from parcel p where p.valid_to is null and p.outlet_id is null and {flt}"""), ids)
    n = db.execute(text("""select count(*) filter (where outlet_id is not null), count(*) from parcel
                           where valid_to is null""")).one()
    return {"linked": n[0], "total": n[1]}


@r.get("/parcels")
def parcels(q: str = "", outlet_id: int | None = None, limit: int = 50, offset: int = 0,
            c: Ctx = Depends(need("land.view")), db: Session = Depends(get_db)):
    s = scoped(select(Parcel).where(Parcel.valid_to.is_(None)), Parcel, c)
    if q:
        s = s.where((Parcel.khasra_no == q.strip()) | (Parcel.ulpin == q.strip()))
    if outlet_id:
        s = s.where(Parcel.outlet_id == outlet_id)
    total, rows = page(db, s.order_by(Parcel.id), limit, offset)
    v = {a.id: a for a in db.scalars(select(AdminUnit).where(AdminUnit.id.in_({p.village_id for p in rows})))}
    o = {x.id: x.code for x in db.scalars(select(Outlet).where(Outlet.id.in_({p.outlet_id for p in rows})))}
    return {"total": total, "disclaimer": DISCLAIMER,
            "rows": [{**row(p), "village_en": v[p.village_id].name_en, "village_hi": v[p.village_id].name_hi,
                      "outlet": o.get(p.outlet_id)} for p in rows]}


@r.get("/parcels/{id_}")
def parcel(id_: int, c: Ctx = Depends(need("land.view")), db: Session = Depends(get_db)):
    p = fetch(db, Parcel, id_, c)
    v = db.get(AdminUnit, p.village_id)
    holders = db.scalars(select(Landholder).where(Landholder.parcel_id == id_, Landholder.valid_to.is_(None)))
    share = db.execute(select(Outlet.code, ParcelCommand.area_ha).join(Outlet).where(ParcelCommand.parcel_id == id_)).all()
    district = v
    while district and district.level != "district":
        district = db.get(AdminUnit, district.parent_id) if district.parent_id else None
    conv = db.scalars(select(AreaUnit).where(AreaUnit.district_id == (district.id if district else 0)))
    return {"parcel": row(p), "village_en": v.name_en, "village_hi": v.name_hi, "disclaimer": DISCLAIMER,
            "commands": [{"outlet": a, "area_ha": round(b, 4)} for a, b in share],
            "holders": [{"id": h.id, "name": mask(h.name), "father_name": mask(h.father_name),
                         "contact": h.contact and "••••••", "share": h.share} for h in holders],
            "local_units": [{"unit": a.unit, "value": round(p.record_area_ha / a.hectares, 3)} for a in conv],
            "history": [row(h) for h in db.scalars(select(ParcelHistory).where(ParcelHistory.parcel_id == id_)
                                                   .order_by(ParcelHistory.effective_date))]}


class Purpose(BaseModel):
    purpose: str = Field(min_length=10, max_length=300)


@r.post("/parcels/{id_}/reveal")
def reveal(id_: int, b: Purpose, c: Ctx = Depends(need("land.reveal")), db: Session = Depends(get_db)):
    p = fetch(db, Parcel, id_, c)
    hs = db.scalars(select(Landholder).where(Landholder.parcel_id == id_, Landholder.valid_to.is_(None))).all()
    audit(db, c.user.username, "owner_revealed", f"parcel:{p.id}", purpose=b.purpose, holders=len(hs))
    db.commit()
    return {"holders": [{"id": h.id, "name": h.name, "father_name": h.father_name, "contact": h.contact,
                         "share": h.share} for h in hs], "disclaimer": DISCLAIMER}


class NameSearch(Purpose):
    name: str = Field(min_length=3, max_length=80)
    legacy_font: bool = False


@r.post("/search-owner")
def search_owner(b: NameSearch, c: Ctx = Depends(need("land.reveal")), db: Session = Depends(get_db)):
    """Accepts Devanagari, Latin or Kruti Dev text. Results stay masked until each parcel is revealed."""
    name = krutidev_to_unicode(b.name) if b.legacy_font else b.name
    key = transliterate(name).replace("%", "").replace("_", "")
    if len(key) < 3:
        raise HTTPException(422, "Give at least 3 letters")
    rows = db.execute(scoped(select(Parcel, Landholder).join(Landholder, Landholder.parcel_id == Parcel.id)
                             .where(Landholder.name_latin.like(f"%{key}%"), Landholder.valid_to.is_(None)), Parcel, c)
                      .limit(50)).all()
    audit(db, c.user.username, "owner_search", purpose=b.purpose, results=len(rows))
    db.commit()
    return [{"parcel_id": p.id, "khasra_no": p.khasra_no, "name": mask(h.name)} for p, h in rows]


class Split(BaseModel):
    effective_date: date
    reason: str = Field(min_length=5, max_length=300)
    parts: list[dict] = Field(min_length=2, max_length=20)  # [{khasra_no, record_area_ha}]


@r.post("/parcels/{id_}/partition")
def partition(id_: int, b: Split, c: Ctx = Depends(need("land.review")), db: Session = Depends(get_db)):
    """Close a parcel and open its parts from the effective date. Maps of the parts are imported separately."""
    p = fetch(db, Parcel, id_, c)
    if p.valid_to:
        raise HTTPException(409, "This parcel is already closed")
    if b.effective_date <= p.valid_from:
        raise HTTPException(422, "Effective date must be after the parcel start date")
    try:
        parts = [(str(x["khasra_no"]).strip()[:40], float(x["record_area_ha"])) for x in b.parts]
    except (KeyError, ValueError, TypeError):
        raise HTTPException(422, "Each part needs khasra_no and record_area_ha")
    if any(not k or a <= 0 for k, a in parts) or len({k for k, _ in parts}) < len(parts):
        raise HTTPException(422, "Parts need distinct khasra numbers and areas above zero")
    if abs(sum(a for _, a in parts) - p.record_area_ha) > 0.001:
        raise HTTPException(422, f"Parts must add up to {p.record_area_ha} ha")
    p.valid_to = b.effective_date - timedelta(days=1)
    new = [Parcel(village_id=p.village_id, khasra_no=k, khatauni_ref=p.khatauni_ref, record_area_ha=a,
                  outlet_id=p.outlet_id, unit_id=p.unit_id, valid_from=b.effective_date, source="partition",
                  is_synthetic=p.is_synthetic) for k, a in parts]
    db.add_all(new)
    db.flush()
    db.add(ParcelHistory(parcel_id=p.id, event="partition", effective_date=b.effective_date,
                         related_parcel_ids=[n.id for n in new], detail={"reason": b.reason}, entered_by=c.user.username,
                         is_synthetic=p.is_synthetic))
    for h in db.scalars(select(Landholder).where(Landholder.parcel_id == p.id, Landholder.valid_to.is_(None))).all():
        h.valid_to = p.valid_to
        db.add_all([Landholder(parcel_id=n.id, name=h.name, name_latin=h.name_latin, father_name=h.father_name,
                               contact=h.contact, share=h.share, valid_from=b.effective_date, source="partition",
                               is_synthetic=h.is_synthetic) for n in new])
    audit(db, c.user.username, "parcel_partition", f"parcel:{p.id}", parts=[n.id for n in new], reason=b.reason)
    db.commit()
    return {"parts": [n.id for n in new]}


@r.get("/review")
def review(status: str = "open", kind: str = "", limit: int = 50, offset: int = 0,
           c: Ctx = Depends(need("land.view")), db: Session = Depends(get_db)):
    s = select(ReviewItem).where(ReviewItem.status == status)
    s = scoped(s, ReviewItem, c)
    if kind:
        s = s.where(ReviewItem.kind == kind)
    total, rows = page(db, s.order_by(ReviewItem.id), limit, offset)
    k = dict(db.execute(select(Parcel.id, Parcel.khasra_no).where(Parcel.id.in_([x.parcel_id for x in rows]))).all())
    return {"total": total, "rows": [{**row(x), "khasra_no": k.get(x.parcel_id)} for x in rows]}


class Decision(BaseModel):
    status: str = Field(pattern="^(accepted|field_check|corrected)$")
    note: str = Field(min_length=5, max_length=500)


@r.post("/review/{id_}")
def decide(id_: int, b: Decision, c: Ctx = Depends(need("land.review", "crop.verify")), db: Session = Depends(get_db)):
    x = fetch(db, ReviewItem, id_, c)
    if x.status not in ("open", "field_check"):
        raise HTTPException(409, "Already decided")
    x.status, x.decision_note, x.decided_by = b.status, b.note, c.user.username
    audit(db, c.user.username, "review_decision", f"review:{id_}", status=b.status, note=b.note)
    db.commit()
    return {"ok": True}
