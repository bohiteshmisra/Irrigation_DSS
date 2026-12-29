"""Calculations, checked against published or hand-worked values."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import numpy as np
import pytest

from app.engine import qc
from app.engine.allocation import DAY, Params, ServiceCanal, solve
from app.engine.demand import DemandParams, crop_period, m3_per_day_to_cusec, mm_ha_to_m3, requirement
from app.engine.eto import extraterrestrial_radiation, hargreaves, penman_monteith
from app.engine.hindi import krutidev_to_unicode, transliterate
from app.engine.kriging import interpolate
from app.engine.network import Network
from app.engine.roadmap import boq, economics, scenario, score
from app.engine.simulator import simulate
from app.engine.trends import mann_kendall


def test_master_prompt_water_requirement_case():
    etc = 4.0 * 1.15 * 10
    r = requirement(etc, 10, conveyance=0.45)
    assert r.etc_mm == pytest.approx(46)
    assert r.net_mm == pytest.approx(36)
    assert r.gross_mm == pytest.approx(80)
    assert mm_ha_to_m3(r.gross_mm, 1) == pytest.approx(800)
    per_day = mm_ha_to_m3(r.gross_mm, 1000) / 10
    assert per_day == pytest.approx(80_000)
    assert m3_per_day_to_cusec(per_day) == pytest.approx(32.7, abs=0.05)


def test_same_case_through_crop_period():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(10)]
    st = [NS(day_from=0, day_to=100, kc_start=1.15, kc_end=1.15, stage="mid")]
    p = DemandParams(conveyance=0.45, distribution=1, application=1, rain_fraction=1)
    q = crop_period(st, date(2025, 12, 1), days, {d: 4.0 for d in days}, {d: 1.0 for d in days}, False, p)
    assert (round(q["etc_mm"], 6), round(q["net_mm"], 6), round(q["gross_mm"], 6)) == (46, 36, 80)


def test_net_requirement_never_negative():
    assert requirement(20, 50).gross_mm == 0


def test_paddy_adds_puddling_nursery_and_percolation():
    p = DemandParams()
    sow = date(2026, 7, 5)
    days = [sow + timedelta(days=i) for i in range(-2, 2)]
    st = [NS(day_from=0, day_to=30, kc_start=1, kc_end=1, stage="initial")]
    q = crop_period(st, sow, days, {d: 5.0 for d in days}, {d: 0 for d in days}, True, p)
    assert q["inputs"]["paddy_extra_mm"] == pytest.approx(2 * 40 / 25 + 150 + 2 * 4, abs=0.1)
    assert q["etc_mm"] == pytest.approx(10)


def test_eto_fao56_example_18():
    # Uccle, 6 July: published ETo 3.9 mm/day (3.88)
    v = penman_monteith(12.3, 21.5, None, 2.078, 22.07, lat=50.8, elevation=100, doy=187, ea=1.409)
    assert v == pytest.approx(3.88, abs=0.02)


def test_ra_and_hargreaves_fao56():
    assert extraterrestrial_radiation(-20, 246) == pytest.approx(32.2, abs=0.1)  # example 8
    assert hargreaves(14.8, 26.6, lat=45.72, doy=196) == pytest.approx(5.0, abs=0.1)  # example 20


def test_mann_kendall():
    r = mann_kendall(range(2015, 2025), [5 + 0.3 * i for i in range(10)])
    assert (r["trend"], r["slope"], r["s"]) == ("falling", 0.3, 45)
    assert mann_kendall(range(8), [3] * 8)["trend"] == "no_trend"
    assert mann_kendall([1, 2], [1, 2])["trend"] == "insufficient_data"


def test_kriging_honours_wells_and_masks():
    rng = np.random.default_rng(1)
    xy = rng.uniform(0, 10000, (30, 2))
    z = 5 + xy[:, 0] / 2000
    far = np.array([[60000.0, 60000.0]])
    est, _, mask, info = interpolate(xy, z, np.vstack([xy[:3], far]), 5000)
    assert info["method"] == "kriging"
    assert np.allclose(est[:3], z[:3], atol=0.05)
    assert info["loo_rmse_m"] < 0.6
    assert mask[:3].all() and not mask[3]
    assert interpolate(xy[:5], z[:5], xy[:1], 5000)[3]["method"] == "idw"


def test_network_trace_and_problems():
    n = Network([("a", 1, 2), ("b", 2, 3), ("c", 2, 4), ("d", 4, 5)])
    assert set(n.downstream("a")) == {"a", "b", "c", "d"}
    assert set(n.upstream("d")) == {"d", "c", "a"}
    assert n.path_to_source("d") == ["a", "c", "d"]
    assert n.problems() == []
    assert any("separate starting" in p for p in Network([("a", 1, 2), ("b", 8, 9)]).problems())
    assert any("loop" in p for p in Network([("a", 1, 2), ("b", 2, 1)]).problems())


def canals(n=4, demand=400_000.0):
    return [ServiceCanal(f"M{i}", demand, 1.0, 1.0, 0.9, [("SRC", 0.9), (f"M{i}", 1.0)], i / (n - 1)) for i in range(n)]


def check_constraints(res, cs, supply, cap, p):
    q = {k["code"]: k["discharge"] for k in res["canals"]}
    for d in range(p.days):
        flow = {}
        for c in cs:
            v = q[c.code][d]
            assert v == 0 or c.q_max * p.min_flow_ratio - 1e-3 <= v <= c.q_max + 1e-3
            for r, e in c.path:
                flow[r] = flow.get(r, 0) + v / e
        assert flow["SRC"] <= supply[d] + 1e-3
        assert all(f <= cap[r] + 1e-3 for r, f in flow.items())
    sat = [k["delivered_m3"] / k["demand_m3"] for k in res["canals"]]
    assert max(sat) - min(sat) <= p.fairness_tolerance + 1e-3


@pytest.mark.parametrize("s", [1.2, 2.5, 5.0])
def test_roster_respects_all_constraints(s):
    cs, p = canals(), Params(days=10, fairness_tolerance=0.1)
    cap = {"SRC": 3.0, **{c.code: 1.0 for c in cs}}
    res = solve(cs, [s] * 10, cap, p)
    assert res["status"] in ("optimal", "feasible")
    check_constraints(res, cs, [s] * 10, cap, p)
    for k in res["canals"]:  # opened canals stay open for at least two days
        runs = "".join("1" if v else "0" for v in k["discharge"]).split("0")
        assert all(len(r) != 1 for r in runs)


def test_ample_supply_meets_demand():
    cs = canals(demand=300_000)
    res = solve(cs, [9] * 10, {"SRC": 9, **{c.code: 1 for c in cs}}, Params(days=10))
    assert res["total_unmet_m3"] <= 50  # rounding of discharge to 4 decimals


def test_priority_goes_to_sensitive_crop_stage():
    cs = canals(2)
    cs[1].weight = 1.5
    res = solve(cs, [0.8] * 10, {"SRC": 9, "M0": 1, "M1": 1}, Params(days=10, fairness_tolerance=1))
    assert res["canals"][1]["delivered_m3"] > res["canals"][0]["delivered_m3"]


def test_last_canal_is_not_sacrificed_for_a_fair_average():
    cs = canals(6, 200_000)
    res = solve(cs, [1.8] * 10, {"SRC": 9, **{c.code: 1 for c in cs}}, Params(days=10, fairness_tolerance=0.3))
    assert min(k["satisfaction"] for k in res["canals"]) > 0.6 * max(k["satisfaction"] for k in res["canals"])


def test_plan_that_delivers_nothing_is_explained():
    # six canals, but supply for only five two-day turns: equal treatment would mean no water for anyone
    cs = canals(6, 200_000)
    res = solve(cs, [1.2] * 10, {"SRC": 9, **{c.code: 1 for c in cs}}, Params(days=10, fairness_tolerance=0.15))
    assert res["status"] == "infeasible" and "fairness" in res["causes"]


def test_infeasible_plan_names_the_cause():
    cs = canals()
    res = solve(cs, [1.0] * 10, {"SRC": 3, **{c.code: 1 for c in cs}}, Params(days=10, min_tail_flow_cumec=2))
    assert res["status"] == "infeasible"
    assert set(res["causes"]) == {"supply", "minimum_flow"}
    assert "supply" in res["explanation"].lower()


def test_small_demand_still_gets_one_minimum_turn():
    c = [ServiceCanal("M", 5000, 1, 0.5, 0.95, [("M", 1.0)], 0)]
    k = solve(c, [1.0] * 10, {"M": 0.5}, Params(days=10))["canals"][0]
    assert k["days_open"] == 2 and k["unmet_m3"] == 0 and k["excess_m3"] == pytest.approx(0.3 * 2 * DAY * 0.95 - 5100, rel=0.01)


def test_one_canal_hand_check():
    c = [ServiceCanal("M", DAY, 1, 1.0, 1.0, [("M", 1.0)], 0)]
    res = solve(c, [1.0], {"M": 1.0}, Params(days=1, min_open_run_days=1))
    assert res["canals"][0]["delivered_m3"] == pytest.approx(DAY, rel=1e-3)


def test_quality_flags():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    vals = [5 + 0.01 * (i % 3) for i in range(10)] + [None, 50, 9.5, 5.01] + [5.2] * 14
    out = qc.check([(t0 + timedelta(minutes=15 * i), v) for i, v in enumerate(vals)], (0, 10), now=t0 + timedelta(days=2))
    f = [x[2] for x in out]
    assert f[10:13] == ["missing", "range", "spike"]
    assert f[-1] == "flatline"
    assert [x[1] for x in out] == vals  # raw values untouched
    assert qc.check([(t0 + timedelta(days=9), 5)], (0, 10), now=t0)[0][2] == "timestamp"


def test_simulator_makes_faults_and_gaps():
    s = simulate(5, 1.2, datetime(2026, 1, 1, tzinfo=timezone.utc), 5000, seed=1)
    assert {x["fault"] for x in s} >= {"spike", "flatline", "gap", "breach", None}
    assert any(x["flow"] is None for x in s)


def test_roadmap_score_cost_and_missing_rate():
    w = {"discharge": 1, "cca": 1}
    assert score({"discharge": 10, "cca": 5}, w) == 75.0
    rates = {"A": {"description": "a", "unit": "no.", "stage": 1, "rate_inr": 100.0, "om_percent": 10},
             "B": {"description": "b", "unit": "no.", "stage": 2, "rate_inr": None, "om_percent": 0}}
    rows, miss = boq([{"equipment": {"A": 2, "B": 1}}], rates, [1])
    assert rows[0]["amount_inr"] == 200 and rows[0]["om_inr_year"] == 20 and miss == []
    assert boq([{"equipment": {"B": 1}}], rates, [2])[1] == ["B"]


def test_economics_by_hand():
    # 100 spent in year 0; from year 1 benefit 60, O&M 10; no discounting; 3 years
    e = economics([100], 10, 60, 1, 0.0, 3)
    assert e["pv_cost_inr"] == 120 and e["pv_benefit_inr"] == 120 and e["bcr"] == 1.0


def test_scenario_without_rates_gives_no_economics():
    s = [{"id": 1, "code": "x", "name": "x", "kind": "tail", "stage": 0, "cca_ha": 10, "equipment": {"Z": 1}, "factors": {"cca": 5}}]
    r = scenario(s, {}, {"weights": {"cca": 1}, "n_sites": 1, "years": 1, "stages": [1], "volume_m3_year": 100, "saving_low": .1,
                         "saving_high": .2, "value_per_m3": 5, "discount": .1, "life_years": 5})
    assert r["missing_rates"] == ["Z"] and r["economics"] == {}


@pytest.mark.parametrize("kd,uni,lat", [("mÙkj izns'k", "उत्तर प्रदेश", "uttar pradesh"), ("flapkbZ", "सिंचाई", "sinchai"),
                                        ("t; izdk'k oekZ", "जय प्रकाश वर्मा", "jay prakash varma"), ("[krkSuh", "खतौनी", "khatauni"),
                                        ("fo|k", "विद्या", "vidya"), ("jktsUæ flag", "राजेन्द्र सिंह", "rajendr sinh")])
def test_krutidev_and_transliteration(kd, uni, lat):
    assert krutidev_to_unicode(kd) == uni
    assert transliterate(uni) == lat
