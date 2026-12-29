"""Module D3: roster optimiser and approval."""
from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, update

from ..engine.allocation import DAY, Params, ServiceCanal, solve
from ..engine.network import Network
from ..models import AllocationPlan, CanalReach, Crop, DemandResult, DemandRun, IrrigationUnit, Outlet, Roster
from .common import (Ctx, Depends, Session, audit, date, fetch, get_db, need, now, page, row, scoped, select, unit_ids)

r = APIRouter(prefix="/allocation", tags=["allocation"])


def build_canals(db: Session, run: DemandRun) -> tuple[list[ServiceCanal], dict, dict]:
    """Turn a demand run into optimiser inputs. Demand is taken at the outlet; canal loss comes from the network."""
    unit = db.get(IrrigationUnit, run.unit_id)
    reaches = {x.id: x for x in db.scalars(select(CanalReach))}
    net = Network([(x.id, x.from_node_id, x.to_node_id) for x in reaches.values()])
    if net.problems():
        raise HTTPException(422, "Canal network has errors: " + "; ".join(net.problems()))
    by_canal = defaultdict(list)
    for x in reaches.values():
        by_canal[x.canal_code].append(x)
    for v in by_canal.values():
        v.sort(key=lambda x: x.ch_from_km)
    crops = {x.id: x for x in db.scalars(select(Crop))}
    dem, wsum, unit_of = defaultdict(float), defaultdict(float), {}
    outlet_eff = defaultdict(float)
    q = select(DemandResult, Outlet.reach_id).join(Outlet).where(DemandResult.run_id == run.id)
    for d, rid in db.execute(q):
        code = reaches[rid].canal_code
        w = crops[d.crop_id].stress_weight.get(d.stage, 1.0)
        dem[code] += d.at_outlet_m3
        wsum[code] += w * d.at_outlet_m3
        # water passes every reach of the canal down to the outlet's reach
        e = 1.0
        for x in by_canal[code]:
            e *= x.conveyance_efficiency
            if x.id == rid:
                break
        outlet_eff[code] += d.at_outlet_m3 / e
        unit_of[code] = d.unit_id
    dist = {}
    out = []
    for code, v in dem.items():
        if v <= 0:
            continue
        first = by_canal[code][0]
        up = net.path_to_source(first.id)[:-1]
        dist[code] = sum(reaches[i].ch_to_km - reaches[i].ch_from_km for i in up)
        path, eff = [], 1.0
        for i in reversed(up):
            eff *= reaches[i].conveyance_efficiency
            path.append((reaches[i].code, eff))
        path = path[::-1] + [(first.code, 1.0)]
        out.append(ServiceCanal(code, v, wsum[code] / v, first.design_discharge_cumec, v / outlet_eff[code], path, dist[code]))
    far = max((x.position for x in out), default=1) or 1
    for x in out:
        x.position = round(x.position / far, 4)
    out.sort(key=lambda x: (x.position, x.code))
    return out, {x.code: x.design_discharge_cumec for x in reaches.values()}, unit_of


class PlanIn(BaseModel):
    demand_run_id: int
    supply_cumec: list[float] | float
    fairness_tolerance: float = Field(0.15, ge=0, le=1)
    min_flow_ratio: float = Field(0.6, ge=0, le=1)
    min_open_run_days: int = Field(2, ge=1, le=7)
    min_tail_flow_cumec: float = Field(0, ge=0, le=1000)


@r.post("/plans")
def create(b: PlanIn, c: Ctx = Depends(need("plan.create")), db: Session = Depends(get_db)):
    run = fetch(db, DemandRun, b.demand_run_id, c)
    supply = b.supply_cumec if isinstance(b.supply_cumec, list) else [b.supply_cumec] * run.days
    if len(supply) != run.days or any(s < 0 or s > 10000 for s in supply):
        raise HTTPException(422, f"Give one supply value, or {run.days} daily values, not below zero")
    canals, cap, _ = build_canals(db, run)
    p = Params(run.days, b.min_flow_ratio, min(b.min_open_run_days, run.days), b.fairness_tolerance, b.min_tail_flow_cumec)
    res = solve(canals, supply, cap, p)
    if res["status"] == "no_demand":
        raise HTTPException(422, "The demand run has no water requirement, so no roster is needed")
    # crop stage and groundwater context for the officer
    res["drivers"] = [{"code": x.code, "weight": round(x.weight, 2), "demand_m3": round(x.demand_m3),
                       "canal_efficiency": round(x.efficiency, 3), "route_efficiency": round(x.path[0][1], 4)} for x in canals]
    plan = AllocationPlan(demand_run_id=run.id, unit_id=run.unit_id, params={**b.model_dump(), "supply_cumec": supply},
                          result=res, status="infeasible" if res["status"] == "infeasible" else "proposed",
                          created_by=c.user.username, source="optimiser", quality_status="good",
                          is_synthetic=run.is_synthetic)
    db.add(plan)
    db.flush()
    audit(db, c.user.username, "plan_created", f"plan:{plan.id}", status=plan.status)
    db.commit()
    return {"id": plan.id, "status": plan.status}


@r.get("/plans")
def plans(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    _, rows = page(db, scoped(select(AllocationPlan), AllocationPlan, c).order_by(AllocationPlan.id.desc()), 30, 0)
    return [{**row(x, "result", "params"), "unmet_m3": x.result.get("total_unmet_m3"),
             "demand_m3": x.result.get("total_demand_m3")} for x in rows]


@r.get("/plans/{id_}")
def plan(id_: int, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    p = fetch(db, AllocationPlan, id_, c)
    run = db.get(DemandRun, p.demand_run_id)
    end = run.period_start + timedelta(days=run.days - 1)
    cur = defaultdict(lambda: [0.0] * run.days)
    q = scoped(select(Roster).where(Roster.plan_id.is_(None), Roster.roster_date.between(run.period_start, end)), Roster, c)
    for x in db.scalars(q):
        cur[x.canal_code][(x.roster_date - run.period_start).days] = x.discharge_cumec if x.is_open else 0.0
    comp = []
    for k in p.result.get("canals", []):
        if k["code"] in cur:
            eff = next(d["canal_efficiency"] for d in p.result["drivers"] if d["code"] == k["code"])
            got = sum(cur[k["code"]]) * DAY * eff
            comp.append({"code": k["code"], "discharge": cur[k["code"]], "days_open": sum(v > 0 for v in cur[k["code"]]),
                         "satisfaction": round(min(got / k["demand_m3"], 1), 4)})
    # the existing roster may call for more water than the forecast supply; say so instead of flattering it
    route = {d["code"]: d["route_efficiency"] for d in p.result.get("drivers", [])}
    need_ = [sum(k["discharge"][d] / route[k["code"]] for k in comp) for d in range(run.days)]
    short_days = sum(n > s * 1.001 for n, s in zip(need_, p.params["supply_cumec"]))
    return {**row(p), "current_needs_cumec": round(max(need_, default=0), 2), "current_short_days": short_days, "period_start": run.period_start.isoformat(), "days": run.days, "current_roster": comp}


class Decide(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(min_length=10, max_length=1000)
    edits: dict[str, list[float]] | None = None  # canal code -> daily discharge


@r.post("/plans/{id_}/decision")
def decide(id_: int, b: Decide, c: Ctx = Depends(need("plan.approve")), db: Session = Depends(get_db)):
    """An officer approves, edits or rejects. Approval stores the roster here; nothing is sent to field equipment."""
    p = fetch(db, AllocationPlan, id_, c)
    if p.status != "proposed":
        raise HTTPException(409, f"Plan is already {p.status}")
    run = db.get(DemandRun, p.demand_run_id)
    canals = {k["code"]: list(k["discharge"]) for k in p.result["canals"]}
    changed = {}
    if b.decision == "approve":
        qmax = {k["code"]: k["q_max"] for k in p.result["canals"]}
        for code, v in (b.edits or {}).items():
            if code not in canals or len(v) != run.days or any(q < 0 or q > qmax[code] * 1.0001 for q in v):
                raise HTTPException(422, f"Edit for {code} must have {run.days} values between 0 and design discharge")
            changed[code] = {"from": canals[code], "to": v}
            canals[code] = v
        if changed:
            check_edit(db, run, canals, p.params["supply_cumec"])
        _, _, unit_of = build_canals(db, run)
        end = run.period_start + timedelta(days=run.days - 1)
        # one approved roster per canal and day: a later approval replaces the overlapping one
        old = db.scalars(select(Roster.plan_id).where(Roster.plan_id.is_not(None), Roster.canal_code.in_(canals),
                                                      Roster.roster_date.between(run.period_start, end)).distinct()).all()
        if old:
            db.execute(delete(Roster).where(Roster.plan_id.in_(old), Roster.canal_code.in_(canals),
                                            Roster.roster_date.between(run.period_start, end)))
            db.execute(update(AllocationPlan).where(AllocationPlan.id.in_(old)).values(status="superseded"))
        for code, qs in canals.items():
            for i, q in enumerate(qs):
                db.add(Roster(plan_id=p.id, canal_code=code, roster_date=run.period_start + timedelta(days=i), is_open=q > 0,
                              discharge_cumec=q, unit_id=unit_of[code], source=f"plan {p.id}", quality_status="good",
                              is_synthetic=p.is_synthetic))
    p.status = "approved" if b.decision == "approve" else "rejected"
    p.decided_by, p.decided_at, p.decision_reason = c.user.username, now(), b.reason
    if changed:
        p.result = {**p.result, "officer_edits": changed}
    audit(db, c.user.username, f"plan_{p.status}", f"plan:{p.id}", reason=b.reason, edits=changed)
    db.commit()
    return {"status": p.status}


def check_edit(db: Session, run: DemandRun, canals: dict, supply: list[float]):
    """An edited roster must still fit the canals and the supply."""
    model, cap, _ = build_canals(db, run)
    for d in range(run.days):
        flow = defaultdict(float)
        for k in model:
            for rc, eff in k.path:
                flow[rc] += canals[k.code][d] / eff
        over = [rc for rc, q in flow.items() if q > cap[rc] * 1.001]
        if over:
            raise HTTPException(422, f"Day {d + 1}: {', '.join(over)} would run above design discharge")
        if flow[model[0].path[0][0]] > supply[d] * 1.001:
            raise HTTPException(422, f"Day {d + 1}: the edited roster needs more than the available supply")


@r.get("/roster")
def roster(start: date, days: int = 10, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    q = scoped(select(Roster).where(Roster.plan_id.is_not(None), Roster.roster_date.between(
        start, start + timedelta(days=min(days, 60) - 1))), Roster, c)
    return [row(x) for x in db.scalars(q.order_by(Roster.canal_code, Roster.roster_date))]


@r.get("/my-outlet")
def my_outlet(c: Ctx = Depends(need("wua")), db: Session = Depends(get_db)):
    """Water User Association view: roster of its own outlet only."""
    o = db.get(Outlet, c.user.outlet_id) if c.user.outlet_id else None
    if not o:
        raise HTTPException(404, "No outlet is assigned to this account")
    code = db.get(CanalReach, o.reach_id).canal_code
    rows = db.scalars(select(Roster).where(Roster.plan_id.is_not(None), Roster.canal_code == code,
                                           Roster.roster_date >= date.today()).order_by(Roster.roster_date).limit(30))
    return {"outlet": o.code, "canal": code, "is_synthetic": o.is_synthetic,
            "roster": [{"date": x.roster_date.isoformat(), "open": x.is_open} for x in rows]}


@r.get("/supply-hint")
def supply_hint(c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    """Forecast from the approved model, or the same period last year when no model beat it."""
    from ..forecast import supply_forecast
    return supply_forecast(db)


__all__ = ["r", "func", "unit_ids"]
