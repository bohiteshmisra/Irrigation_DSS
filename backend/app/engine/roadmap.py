"""SCADA roadmap: site scoring, staged bill of quantities, and scenario economics."""

FACTORS = ["discharge", "cca", "gap", "tail_shortage", "losses", "structure_condition", "power_network",
           "access_security"]
DEFAULT_WEIGHTS = {"discharge": 20, "cca": 15, "gap": 15, "tail_shortage": 15, "losses": 10,
                   "structure_condition": 10, "power_network": 10, "access_security": 5}
STAGES = {
    0: ("Baseline", "Asset survey, gauge calibration, rating curves, network survey", "Data for pilot canal is verified"),
    1: ("Monitor", "Level, flow and gate-position sensors, RTUs, telemetry, control room view",
        "Data availability and accuracy targets are met for one season"),
    2: ("Supervise", "Motorised gates, operator-controlled remote operation within the SCADA system",
        "Safety, manual override and operator training are proven"),
    3: ("Optimise", "DSS recommends gate schedules; operator approves each one", "Benefits are independently evaluated"),
}
RISKS = ["Power or network failure at remote sites", "Theft or damage of field equipment",
         "Rating curves drift after silting", "Gate structures unfit for motorising without civil repair",
         "Operator training or O&M funding falls behind installation"]


def score(factors: dict, weights: dict) -> float:
    """Weighted mean of 0-10 factor scores, as 0-100."""
    tot = sum(weights.get(f, 0) for f in FACTORS)
    if tot <= 0:
        raise ValueError("At least one weight must be above zero")
    return round(sum(weights.get(f, 0) * float(factors.get(f, 0)) for f in FACTORS) / tot * 10, 1)


def boq(sites, rates: dict, stages) -> tuple[list, list]:
    """Aggregate quantities by rate item. Items without a user-entered rate are reported, never guessed."""
    qty: dict[str, float] = {}
    for s in sites:
        for code, n in s["equipment"].items():
            r = rates.get(code)
            if r is None or r["stage"] in stages:
                qty[code] = qty.get(code, 0) + n
    rows, missing = [], []
    for code, n in sorted(qty.items()):
        r = rates.get(code)
        if not r or r["rate_inr"] is None:
            missing.append(code)
        rate = r["rate_inr"] if r else None
        rows.append({"code": code, "description": r["description"] if r else code, "unit": r["unit"] if r else "no.",
                     "stage": r["stage"] if r else None, "quantity": n, "rate_inr": rate,
                     "amount_inr": None if rate is None else rate * n,
                     "om_inr_year": None if rate is None else rate * n * r["om_percent"] / 100})
    return rows, missing


def economics(capex_by_year: list[float], om_full: float, saving_m3_full: float, value_per_m3: float,
              discount: float, life_years: int) -> dict:
    """Benefits and O&M start the year after each instalment, in proportion to capital installed."""
    total = sum(capex_by_year)
    if total <= 0:
        return {"npv_inr": None, "bcr": None}
    pvc = pvb = done = 0.0
    for y in range(life_years):
        f = 1 / (1 + discount) ** y
        share = done / total
        cap = capex_by_year[y] if y < len(capex_by_year) else 0.0
        pvc += f * (cap + om_full * share)
        pvb += f * saving_m3_full * value_per_m3 * share
        done += cap
    return {"npv_inr": round(pvb - pvc), "bcr": round(pvb / pvc, 2), "pv_cost_inr": round(pvc),
            "pv_benefit_inr": round(pvb)}


def scenario(sites, rates, p: dict) -> dict:
    """p: weights, n_sites, years, stages, volume_m3_year, saving_low/high (share), value_per_m3, discount, life_years."""
    ranked = sorted(({**s, "score": score(s["factors"], p["weights"])} for s in sites), key=lambda s: -s["score"])
    chosen = ranked[: p["n_sites"]]
    years = max(1, p["years"])
    per = -(-len(chosen) // years) if chosen else 0
    for i, s in enumerate(chosen):
        s["year"] = i // per + 1
    rows, missing = boq(chosen, rates, p["stages"])
    capex = []
    for y in range(1, years + 1):
        capex.append(sum(r["amount_inr"] or 0 for r in boq([s for s in chosen if s["year"] == y], rates, p["stages"])[0]))
    om = sum(r["om_inr_year"] or 0 for r in rows)
    cover = sum(s["cca_ha"] for s in chosen) / max(sum(s["cca_ha"] for s in ranked), 1e-9)
    lo, hi = (p["volume_m3_year"] * p[k] * cover for k in ("saving_low", "saving_high"))
    econ = {}
    if not missing and p.get("value_per_m3"):
        e = lambda sv, cost=1.0, disc=p["discount"]: economics([c * cost for c in capex], om * cost, sv,
                                                               p["value_per_m3"], disc, p["life_years"])
        econ = {"low": e(lo), "high": e(hi), "sensitivity": [
            {"case": "Cost +20%", "low": e(lo, 1.2)["bcr"], "high": e(hi, 1.2)["bcr"]},
            {"case": "Cost -20%", "low": e(lo, 0.8)["bcr"], "high": e(hi, 0.8)["bcr"]},
            {"case": "Discount rate +3 points", "low": e(lo, 1, p["discount"] + .03)["bcr"],
             "high": e(hi, 1, p["discount"] + .03)["bcr"]}]}
    keep = ("id", "code", "name", "kind", "score", "year", "stage", "cca_ha")
    return {"sites": [{k: s.get(k) for k in keep} for s in chosen], "boq": rows, "missing_rates": missing,
            "capex_by_year": capex, "capex_inr": sum(capex), "om_inr_year": round(om),
            "saving_m3_low": round(lo), "saving_m3_high": round(hi), "coverage": round(cover, 3), "economics": econ,
            "stages": [{"stage": k, "name": STAGES[k][0], "scope": STAGES[k][1], "gate": STAGES[k][2]}
                       for k in p["stages"]], "risks": RISKS,
            "dependencies": ["Each stage starts only after the previous stage gate is met",
                             "Supervise and Optimise need motorised gates with local manual override",
                             "Control stays in the SCADA network zone; this portal is read-only"]}
