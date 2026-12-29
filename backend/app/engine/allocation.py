"""Roster optimiser: mixed-integer programme solved with HiGHS (through SciPy).

Variables, per canal u with outlets and day d: open flag x[u,d], head discharge q[u,d]; per canal: unmet volume and
satisfaction ratio. Reach flow is linear in q because each upstream reach carries q / (efficiency from that reach to
the canal head). Fairness keeps the satisfaction of every canal within one band, so a tail canal cannot be sacrificed
while the average of the tail half still looks fair.
"""
from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

DAY = 86400.0


@dataclass
class ServiceCanal:
    code: str
    demand_m3: float  # at the outlets, for the whole period
    weight: float  # crop-stage priority
    q_max: float  # design discharge at the canal head, cumec
    efficiency: float  # canal head to its outlets
    path: list  # [(reach_code, efficiency from that reach's head to this canal's head)]
    position: float  # 0 = head, 1 = tail


@dataclass
class Params:
    days: int = 10
    min_flow_ratio: float = 0.6  # below this share of design flow a canal cannot command its outlets
    min_open_run_days: int = 2
    fairness_tolerance: float = 0.15
    min_tail_flow_cumec: float = 0.0  # flow that must always enter the source reach
    time_limit_s: float = 30


GROUPS = ["supply", "reach_capacity", "minimum_flow", "fairness"]


def solve(canals: list[ServiceCanal], supply: list[float], capacity: dict[str, float], p: Params,
          relax: str | None = None) -> dict:
    """relax names one constraint group to drop; used to explain infeasibility."""
    active = [c for c in canals if c.demand_m3 > 0]
    n, D = len(active), p.days
    if n == 0:
        return {"status": "no_demand", "canals": [], "binding": [], "daily": []}
    if len(supply) != D:
        raise ValueError("Supply must be given for each day")
    nx = n * D
    X, Q = (lambda u, d: u * D + d), (lambda u, d: nx + u * D + d)
    S, U = 2 * nx, (lambda u: 2 * nx + nx + u)  # starts, then unmet
    ST = lambda u, d: S + u * D + d
    L = 3 * nx + n  # lowest satisfaction of any canal
    nv = L + 1
    c = np.zeros(nv)
    total = sum(k.demand_m3 for k in active)
    for u, k in enumerate(active):
        c[U(u)] = k.weight / total
        c[ST(u, 0):ST(u, D - 1) + 1] = 1e-4  # avoid needless opening and closing
    turn = lambda k: k.q_max * p.min_flow_ratio * p.min_open_run_days * k.efficiency * DAY * 1.001
    r_, c_, v_, lo, hi, names = [], [], [], [], [], []

    def row(terms, l, h, name):
        for col, val in terms:
            r_.append(len(lo)), c_.append(col), v_.append(val)
        lo.append(l), hi.append(h), names.append(name)

    for u, k in enumerate(active):
        vol = k.efficiency * DAY
        row([(Q(u, d), vol) for d in range(D)] + [(U(u), 1)], k.demand_m3, np.inf, ("demand", k.code))
        # the smallest possible turn may exceed a small demand; it is still allowed, or the canal could never open
        row([(Q(u, d), vol) for d in range(D)], -np.inf, max(k.demand_m3 * 1.02, turn(k)), ("no_excess", k.code))
        for d in range(D):
            row([(Q(u, d), 1), (X(u, d), -k.q_max)], -np.inf, 0, ("canal_max", k.code))
            row([(Q(u, d), 1), (X(u, d), -k.q_max * p.min_flow_ratio)], 0, np.inf, ("canal_min", k.code))
            prev = [(X(u, d - 1), 1)] if d else []
            row([(ST(u, d), 1), (X(u, d), -1)] + prev, 0, np.inf, ("start", k.code))
            if p.min_open_run_days > 1 and d + p.min_open_run_days <= D:
                m = p.min_open_run_days
                row([(X(u, t), 1) for t in range(d, d + m)] + [(ST(u, d), -m)], 0, np.inf, ("run", k.code))
            elif p.min_open_run_days > 1:
                row([(ST(u, d), 1)], -np.inf, 0, ("run", k.code))
    reaches: dict[str, list] = {}
    for u, k in enumerate(active):
        for rc, eff in k.path:
            reaches.setdefault(rc, []).append((u, 1 / eff))
    source = active[0].path[0][0]
    for d in range(D):
        flow = [(Q(u, d), f) for u, f in reaches[source]]
        if relax != "supply":
            row(flow, -np.inf, supply[d], ("supply", "source"))
        if p.min_tail_flow_cumec > 0 and relax != "minimum_flow":
            row(flow, p.min_tail_flow_cumec, np.inf, ("minimum_flow", "source"))
        if relax != "reach_capacity":
            for rc, us in reaches.items():
                row([(Q(u, d), f) for u, f in us], -np.inf, capacity[rc], ("reach_capacity", rc))
    med = float(np.median([k.position for k in active]))
    head = [u for u, k in enumerate(active) if k.position <= med]
    if n > 1 and relax != "fairness":
        for u, k in enumerate(active):
            sat = [(Q(u, d), k.efficiency * DAY / k.demand_m3) for d in range(D)]
            row(sat + [(L, -1)], 0, np.inf, ("floor", k.code))
            if turn(k) <= k.demand_m3 * 1.02:
                row(sat + [(L, -1)], -np.inf, p.fairness_tolerance, ("fairness", k.code))
    A = coo_matrix((v_, (r_, c_)), shape=(len(lo), nv)).tocsr()
    lb, ub = np.zeros(nv), np.full(nv, np.inf)
    ub[:nx] = 1
    ub[S:S + nx] = 1
    integ = np.zeros(nv)
    integ[:nx] = 1
    integ[S:S + nx] = 1
    res = milp(c, constraints=LinearConstraint(A, lo, hi), bounds=Bounds(lb, ub), integrality=integ,
               options={"time_limit": p.time_limit_s, "mip_rel_gap": 0.005})
    moved = 0.0 if res.x is None else float(res.x[nx:2 * nx].sum())
    if res.x is None or moved < 1e-6:
        # a plan that delivers nothing "fairly" is no plan, so it is reported like an infeasible one
        if relax:
            return {"status": "infeasible"}
        causes = [g for g in GROUPS if solve(canals, supply, capacity, p, relax=g)["status"] in ("optimal", "feasible")]
        return {"status": "infeasible", "causes": causes, "explanation": explain(causes, supply, p), "canals": [],
                "binding": [], "daily": []}
    x = res.x
    act = A @ x
    binding = {}
    for i, nm in enumerate(names):
        if nm[0] in GROUPS:
            tol = max(1e-6, 1e-3 * max(abs(hi[i]) if np.isfinite(hi[i]) else 0, abs(lo[i]) if np.isfinite(lo[i]) else 0))
            if (np.isfinite(hi[i]) and hi[i] - act[i] <= tol) or (np.isfinite(lo[i]) and act[i] - lo[i] <= tol):
                binding[nm] = binding.get(nm, 0) + 1
    out = []
    for u, k in enumerate(active):
        q = [round(float(x[Q(u, d)]), 4) if x[X(u, d)] > 0.5 else 0.0 for d in range(D)]
        got = sum(q) * DAY * k.efficiency
        out.append({"code": k.code, "position": round(k.position, 3), "group": "head" if u in head else "tail",
                    "demand_m3": round(k.demand_m3), "delivered_m3": round(got),
                    "unmet_m3": round(max(k.demand_m3 - got, 0)), "excess_m3": round(max(got - k.demand_m3 * 1.02, 0)), "satisfaction": round(min(got / k.demand_m3, 1), 4),
                    "weight": k.weight, "q_max": k.q_max, "days_open": sum(v > 0 for v in q), "discharge": q})
    daily = [round(float(sum(x[Q(u, d)] * f for u, f in reaches[source])), 4) for d in range(D)]
    grp = lambda g: round(sum(o["delivered_m3"] for o in out if o["group"] == g)
                          / max(sum(o["demand_m3"] for o in out if o["group"] == g), 1), 4)
    return {"status": "optimal" if res.status == 0 else "feasible", "canals": out, "daily": daily,
            "supply": [float(s) for s in supply], "head_satisfaction": grp("head"), "tail_satisfaction": grp("tail"),
            "total_demand_m3": round(total), "total_unmet_m3": sum(o["unmet_m3"] for o in out),
            "binding": [{"constraint": a, "where": b, "times": t} for (a, b), t in sorted(binding.items())]}


def explain(causes, supply, p: Params) -> str:
    msg = {"supply": f"Forecast supply (lowest day {min(supply):.2f} cumec) is too small for the other limits.",
           "minimum_flow": f"The minimum flow of {p.min_tail_flow_cumec} cumec cannot be kept.",
           "reach_capacity": "One or more reaches cannot carry the flow the other limits require.",
           "fairness": f"All canals cannot be kept within {p.fairness_tolerance:.0%} of each other, "
                       "given the minimum running flow and turn length."}
    if not causes:
        return "No single constraint explains this; at least two limits conflict. Loosen more than one."
    return " ".join(msg[c] for c in causes) + " Relaxing any one of these makes the plan possible."
