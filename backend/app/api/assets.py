"""Module E: assets, work orders and rule-based maintenance alerts."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..models import Asset, WorkOrder
from .common import Ctx, Depends, Session, audit, date, fetch, get_db, need, now, page, row, scoped, select

r = APIRouter(prefix="/assets", tags=["assets"])


@r.get("")
def assets(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    out = []
    for a in db.scalars(scoped(select(Asset), Asset, c).order_by(Asset.code)):
        due = (a.last_pm or a.installed_on or date.today()) + timedelta(days=a.pm_interval_days)
        out.append({**row(a), "next_pm": due.isoformat(), "pm_overdue": due < date.today()})
    return out


@r.get("/work-orders")
def orders(status: str = "open", c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    total, rows = page(db, scoped(select(WorkOrder).where(WorkOrder.status == status), WorkOrder, c)
                       .order_by(WorkOrder.opened_at.desc()), 200, 0)
    a = {x.id: x for x in db.scalars(select(Asset).where(Asset.id.in_([w.asset_id for w in rows])))}
    t = now()
    return {"total": total, "rows": [{**row(w), "asset": a[w.asset_id].code, "asset_name": a[w.asset_id].name,
                                      "command_ha": a[w.asset_id].command_ha,
                                      "downtime_h": round(((w.closed_at or t) - w.opened_at).total_seconds() / 3600, 1)
                                      if w.kind == "breakdown" else None} for w in rows]}


class Order(BaseModel):
    asset_id: int
    kind: str = Field(pattern="^(breakdown|preventive)$")
    description: str = Field(min_length=5, max_length=1000)
    due_on: date | None = None


@r.post("/work-orders")
def open_order(b: Order, c: Ctx = Depends(need("asset.write")), db: Session = Depends(get_db)):
    a = fetch(db, Asset, b.asset_id, c)
    w = WorkOrder(asset_id=a.id, unit_id=a.unit_id, kind=b.kind, description=b.description, due_on=b.due_on,
                  opened_at=now(), created_by=c.user.username, quality_status="good")
    db.add(w)
    if b.kind == "breakdown":
        a.status = "breakdown"
    db.flush()
    audit(db, c.user.username, "work_order_opened", a.code, id=w.id, kind=b.kind)
    db.commit()
    return {"id": w.id}


class Close(BaseModel):
    note: str = Field(min_length=5, max_length=1000)
    running_hours: float | None = Field(None, ge=0)


@r.post("/work-orders/{id_}/close")
def close_order(id_: int, b: Close, c: Ctx = Depends(need("asset.write")), db: Session = Depends(get_db)):
    w = fetch(db, WorkOrder, id_, c)
    if w.status != "open":
        raise HTTPException(409, "Already closed")
    a = db.get(Asset, w.asset_id)
    if b.running_hours is not None:
        if b.running_hours < a.running_hours:
            raise HTTPException(422, "Running hours cannot go down")
        a.running_hours = b.running_hours
    w.status, w.closed_at, w.closure_note = "closed", now(), b.note
    other = db.scalar(select(WorkOrder.id).where(WorkOrder.asset_id == a.id, WorkOrder.status == "open",
                                                 WorkOrder.kind == "breakdown", WorkOrder.id != w.id).limit(1))
    if w.kind == "breakdown" and not other:
        a.status = "working"
    if w.kind == "preventive":
        a.last_pm = date.today()
    audit(db, c.user.username, "work_order_closed", a.code, id=id_, note=b.note)
    db.commit()
    return {"ok": True}
