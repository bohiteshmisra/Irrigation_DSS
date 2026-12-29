"""Module F: KPIs, evaluation and reports."""
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from ..kpis import FUNCS, compute, compute_all, has_demo
from ..models import IrrigationUnit, KpiDefinition, KpiValue
from ..reports.docs import MIME, build_report
from .common import Ctx, Depends, Session, audit, date, get_db, in_scope, need, row, select

r = APIRouter(prefix="/kpi", tags=["kpis and reports"])


def period(kind: str, on: date) -> tuple[date, date]:
    if kind == "month":
        end = on.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if kind == "season":
        return on - timedelta(days=119), on
    if kind == "10day":
        return on - timedelta(days=9), on
    raise HTTPException(422, "Period must be 10day, month or season")


def status_of(d: KpiDefinition, v: float | None) -> str:
    if v is None or d.target is None:
        return "na"
    return "met" if (v >= d.target if d.higher_is_better else v <= d.target) else "missed"


def kpi_rows(db: Session, unit: IrrigationUnit, a: date, b: date, codes: set[str] | None = None) -> list[dict]:
    out = []
    for d in db.scalars(select(KpiDefinition).order_by(KpiDefinition.code)):
        if codes and d.code not in codes:
            continue
        v = compute(db, d.code, unit, a, b)
        out.append({**row(d), **v, "status": status_of(d, v["value"])})
    return out


@r.get("")
def kpis(unit_id: int | None = None, kind: str = "10day", codes: str = "", c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    unit = in_scope(db, unit_id, c)
    a, b = period(kind, date.today())
    return {"unit": row(unit), "start": a.isoformat(), "end": b.isoformat(), "rows": kpi_rows(db, unit, a, b, set(filter(None, codes.split(",")))),
            "is_synthetic": has_demo(db)}


@r.get("/compare")
def compare(code: str, kind: str = "10day", c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """The same KPI for each unit directly below the user's unit."""
    if code not in FUNCS:
        raise HTTPException(404)
    a, b = period(kind, date.today())
    # skip levels with a single child so that the comparison shows real alternatives
    cur = db.get(IrrigationUnit, c.user.unit_id)
    kids = db.scalars(select(IrrigationUnit).where(IrrigationUnit.parent_id == cur.id)).all()
    while len(kids) == 1:
        cur = kids[0]
        kids = db.scalars(select(IrrigationUnit).where(IrrigationUnit.parent_id == cur.id)).all()
    return [{"unit": row(k), **compute(db, code, k, a, b)} for k in kids]


class Definition(BaseModel):
    baseline: float | None = None
    target: float | None = None
    owner_role: str = Field(max_length=30)


@r.put("/{code}")
def edit(code: str, b: Definition, c: Ctx = Depends(need("kpi.run")), db: Session = Depends(get_db)):
    d = db.get(KpiDefinition, code)
    if not d:
        raise HTTPException(404)
    old = {"baseline": d.baseline, "target": d.target, "owner_role": d.owner_role}
    d.baseline, d.target, d.owner_role = b.baseline, b.target, b.owner_role
    d.source, d.is_synthetic = f"set by {c.user.username}", False
    audit(db, c.user.username, "kpi_target_changed", code, old=old, new=b.model_dump())
    db.commit()
    return {"ok": True}


@r.post("/snapshot")
def snapshot(unit_id: int | None = None, kind: str = "month", c: Ctx = Depends(need("kpi.run")),
             db: Session = Depends(get_db)):
    unit = in_scope(db, unit_id, c)
    a, b = period(kind, date.today())
    n = compute_all(db, unit, a, b, has_demo(db))
    audit(db, c.user.username, "kpi_snapshot", unit.code, start=a, end=b)
    db.commit()
    return {"saved": n}


@r.get("/history")
def history(code: str, unit_id: int | None = None, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    unit = in_scope(db, unit_id, c)
    q = (select(KpiValue).where(KpiValue.kpi_code == code, KpiValue.unit_id == unit.id)
         .order_by(KpiValue.period_end, KpiValue.id))
    return [row(x) for x in db.scalars(q)]


@r.get("/evaluate")
def evaluate(code: str, with_unit: int, without_unit: int, before_start: date, before_end: date, after_start: date,
             after_end: date, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """Before/after and with/without comparison, and the difference between them."""
    if code not in FUNCS:
        raise HTTPException(404)
    if not before_start <= before_end < after_start <= after_end:
        raise HTTPException(422, "The before period must end ahead of the after period")
    if with_unit == without_unit:
        raise HTTPException(422, "Choose two different units")
    w, o = in_scope(db, with_unit, c), in_scope(db, without_unit, c)
    v = {k: compute(db, code, u, a, b)["value"] for k, u, a, b in (
        ("with_before", w, before_start, before_end), ("with_after", w, after_start, after_end),
        ("without_before", o, before_start, before_end), ("without_after", o, after_start, after_end))}
    ok = None not in v.values()
    return {**v, "with_unit": w.name_en, "without_unit": o.name_en,
            "change_with": round(v["with_after"] - v["with_before"], 4) if ok else None,
            "change_without": round(v["without_after"] - v["without_before"], 4) if ok else None,
            "difference": round((v["with_after"] - v["with_before"]) - (v["without_after"] - v["without_before"]), 4)
            if ok else None,
            "note": "The difference is an effect of the work only if both units would otherwise have changed alike."
            if ok else "Not enough data for all four values"}


@r.get("/report.{fmt}")
def report(fmt: str, kind: str = "month", lang: str = "en", unit_id: int | None = None,
           c: Ctx = Depends(need("report")), db: Session = Depends(get_db)):
    """kind: month, season or division (division review adds rosters, works and open alerts)."""
    if fmt not in MIME or lang not in ("en", "hi") or kind not in ("month", "season", "division"):
        raise HTTPException(422, "Unknown format, language or report")
    unit = in_scope(db, unit_id, c)
    a, b = period("month" if kind != "season" else "season", date.today())
    body = build_report(db, unit, kind, a, b, kpi_rows(db, unit, a, b), fmt, lang, has_demo(db))
    audit(db, c.user.username, "export", f"report:{kind}", format=fmt, lang=lang, unit=unit.code)
    db.commit()
    return Response(body, media_type=MIME[fmt], headers={
        "Content-Disposition": f'attachment; filename="irrigation_{kind}_{unit.code}_{b}_{lang}.{fmt}"'})
