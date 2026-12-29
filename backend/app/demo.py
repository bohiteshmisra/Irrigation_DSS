"""Synthetic pilot canal command. Every record is flagged is_synthetic. Places, people and figures are fictional."""
import random
from datetime import date, datetime, timedelta, timezone
from math import cos, pi, radians, sin

import numpy as np
from pyproj import Transformer
from sqlalchemy import select

from . import models as m
from .api.crop import compute_demand, season_of
from .api.land import link_parcels
from .engine.demand import DemandParams
from .engine.hindi import transliterate
from .security import hasher

SRC = "synthetic pilot generator"
TR = Transformer.from_crs(32644, 4326, always_xy=True)
X0, Y0 = Transformer.from_crs(4326, 32644, always_xy=True).transform(80.62, 26.72)
ROT = radians(-14)
FLAG = {"is_synthetic": True, "source": SRC, "quality_status": "synthetic"}


def ll(x_km, y_km):
    """Local command grid (km) to longitude and latitude, rotated so that canals are not axis-aligned."""
    x, y = x_km * 1000, y_km * 1000
    lon, lat = TR.transform(X0 + x * cos(ROT) - y * sin(ROT), Y0 + x * sin(ROT) + y * cos(ROT))
    return f"{lon:.7f} {lat:.7f}"


def line(a, b, bend=0.12):
    pts = []
    for i in range(9):
        t = i / 8
        off = bend * sin(2 * pi * t)
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = (dx * dx + dy * dy) ** 0.5
        pts.append(ll(a[0] + dx * t - dy / n * off, a[1] + dy * t + dx / n * off))
    return f"SRID=4326;LINESTRING({','.join(pts)})"


def pt(p): return f"SRID=4326;POINT({ll(*p)})"


def poly(x1, y1, x2, y2, multi=False):
    r = ",".join(ll(*p) for p in ((x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)))
    return f"SRID=4326;MULTIPOLYGON((({r})))" if multi else f"SRID=4326;POLYGON(({r}))"


def load(db, password: str) -> dict:
    if db.scalar(select(m.CanalReach.id).limit(1)):
        raise RuntimeError("The database already has canals. Demo data can only be loaded into an empty system")
    rnd, rng = random.Random(7), np.random.default_rng(7)
    today = date.today()

    def add(o):
        for k, v in FLAG.items():
            setattr(o, k, v)
        db.add(o)
        return o

    # ----- units -----
    root = db.scalar(select(m.IrrigationUnit).where(m.IrrigationUnit.parent_id.is_(None)))
    U = {}

    def unit(code, level, en, hi, parent):
        u = add(m.IrrigationUnit(level=level, code=code, name_en=en, name_hi=hi, parent_id=parent.id, path="x"))
        db.flush()
        u.path = f"{parent.path}{u.id}/"
        U[code] = u
        return u
    z = unit("Z-DEMO", "zone", "Demo Zone", "प्रदर्शन अंचल", root)
    ci = unit("C-DEMO", "circle", "Demo Circle", "प्रदर्शन मण्डल", z)
    d1 = unit("DIV-1", "division", "Demo Division 1", "प्रदर्शन खण्ड 1", ci)
    d2 = unit("DIV-2", "division", "Demo Division 2", "प्रदर्शन खण्ड 2", ci)
    for n, div in ((1, d1), (2, d1), (3, d2)):
        s = unit(f"SUB-{n}", "subdivision", f"Demo Sub-division {n}", f"प्रदर्शन उपखण्ड {n}", div)
        unit(f"SEC-{n}", "section", f"Demo Section {n}", f"प्रदर्शन अनुभाग {n}", s)
    A = {}

    def admin(code, level, en, hi, parent, geom=None):
        a = add(m.AdminUnit(level=level, lgd_code=code, name_en=en, name_hi=hi, parent_id=parent and parent.id, geom=geom))
        db.flush()
        A[code] = a
        return a
    st = admin("DEMO-ST", "state", "Uttar Pradesh", "उत्तर प्रदेश", None)
    di = admin("DEMO-DT", "district", "Demo District", "प्रदर्शन जनपद", st)
    te = admin("DEMO-TH", "tehsil", "Demo Tehsil", "प्रदर्शन तहसील", di)
    for n, (en, hi) in enumerate((("Demo Block North", "प्रदर्शन विकासखण्ड उत्तर"), ("Demo Block South", "प्रदर्शन विकासखण्ड दक्षिण"),
                                  ("Demo Block East", "प्रदर्शन विकासखण्ड पूर्व")), 1):
        b = admin(f"DEMO-BL{n}", "block", en, hi, te)
        gp = admin(f"DEMO-GP{n}", "gram_panchayat", f"Demo Gram Panchayat {n}", f"प्रदर्शन ग्राम पंचायत {n}", b)
        for v in range(1, 4):
            vu = admin(f"DEMO-V{n}{v}", "village", f"Demo Village {n}{v}", f"प्रदर्शन ग्राम {n}{v}", gp)
            add(m.UnitAdminMap(irrigation_unit_id=U[f"SEC-{n}"].id, admin_unit_id=vu.id))
        add(m.BlockAssessment(block_id=b.id, assessment_year=today.year - 1, category=("semi_critical", "safe", "critical")[n - 1]))
    add(m.AreaUnit(district_id=di.id, unit="bigha", hectares=0.2529))
    add(m.AreaUnit(district_id=di.id, unit="biswa", hectares=0.2529 / 20))

    # ----- canals -----
    nodes = {}

    def node(p, kind="junction"):
        k = (round(p[0], 3), round(p[1], 3))
        if k not in nodes:
            nodes[k] = add(m.NetworkNode(code=f"DN{len(nodes) + 1:03d}", kind=kind, geom=pt(p)))
            db.flush()
        return nodes[k]
    R = []

    def reach(code, canal, typ, en, hi, a, b, c0, c1, q, sec, eff, tail=False, cca=None):
        depth = round(0.55 * q ** 0.33, 2)
        r = add(m.CanalReach(code=code, canal_code=canal, canal_type=typ, name_en=en, name_hi=hi, from_node_id=node(a).id,
                             to_node_id=node(b).id, ch_from_km=c0, ch_to_km=c1, design_discharge_cumec=q, fsd_m=depth,
                             bed_width_m=round(2.2 * q ** 0.5, 1), bed_slope=round(1 / rnd.randint(4000, 8000), 6),
                             lining="lined" if typ == "branch" else "unlined", cca_ha=cca, is_tail=tail,
                             condition=rnd.choice(["good", "fair", "fair", "poor"]), conveyance_efficiency=eff,
                             last_desilted=today - timedelta(days=rnd.randint(100, 1500)), unit_id=U[sec].id, geom=line(a, b)))
        db.flush()
        R.append(r)
        return r
    node((0, 0), "headworks")
    xs, qs = [0, 8, 16, 24], [3.9, 2.6, 1.3]
    for i in range(3):
        reach(f"DBC-R{i + 1}", "DBC", "branch", "Demo Branch Canal", "प्रदर्शन शाखा नहर", (xs[i], 0), (xs[i + 1], 0), xs[i], xs[i + 1],
              qs[i], ("SEC-1", "SEC-2", "SEC-3")[i], (0.97, 0.965, 0.96)[i], cca=(7020, 4680, 2340)[i])
    outlets = []
    for d, (x, sgn) in enumerate(((8, 1), (16, -1), (24, 1)), 1):
        sec = f"SEC-{d}"
        for k in range(3):
            reach(f"D{d}-R{k + 1}", f"D{d}", "distributary", f"Demo Distributary {d}", f"प्रदर्शन रजवाहा {d}", (x, sgn * 3 * k),
                  (x, sgn * 3 * (k + 1)), 3 * k, 3 * (k + 1), (1.24, 0.83, 0.43)[k], sec, 0.96, cca=(2340, 1560, 780)[k])
            y, M = sgn * 3 * (k + 1), f"D{d}.M{k + 1}"
            cut = [0, 1.3, 2.6, 3.9]
            for j in range(3):
                r = reach(f"{M}-R{j + 1}", M, "minor", f"Demo Minor {d}.{k + 1}", f"प्रदर्शन अल्पिका {d}.{k + 1}", (x + cut[j], y), (x + cut[j + 1], y),
                          cut[j], cut[j + 1], (0.40, 0.27, 0.14)[j], sec, 0.975, tail=j == 2, cca=260)
                o = add(m.Outlet(code=f"{M}-O{j + 1}", reach_id=r.id, chainage_km=cut[j] + 0.65, design_discharge_cumec=0.13, cca_ha=260,
                                 potential_created_ha=235, unit_id=r.unit_id, geom=pt((x + cut[j] + 0.65, y)),
                                 command_geom=poly(x + cut[j], y - 1, x + cut[j + 1], y + 1)))
                db.flush()
                outlets.append((o, x + cut[j], y - 1, d, k, j))
    by = {r.code: r for r in R}
    by["D2-R3"].op_status = "silted"
    by["D3.M3-R3"].op_status = "closed"
    for code, kind, name, rc, p in (("ST-HW", "headworks", "Demo headworks", "DBC-R1", (0, 0)), ("ST-CR1", "regulator", "Cross regulator 1", "DBC-R2", (8, 0)),
                                    ("ST-CR2", "regulator", "Cross regulator 2", "DBC-R3", (16, 0)), ("ST-F1", "fall", "Fall at km 4", "DBC-R1", (4, 0)),
                                    ("ST-E1", "escape", "Escape at km 12", "DBC-R2", (12, 0)), ("ST-PC", "pump_canal", "Demo pump canal", "D3-R1", (24, 1.5)),
                                    ("ST-TW1", "tube_well", "State tube well 1", "D1.M1-R2", (10, 3.3)), ("ST-TW2", "tube_well", "State tube well 2", "D2.M3-R3", (19.4, -9.3))):
        add(m.Structure(code=code, kind=kind, name=name, reach_id=by[rc].id, unit_id=by[rc].unit_id, geom=pt(p), condition=rnd.choice(["good", "fair", "poor"])))

    # ----- gauges: about 13 months for all reaches, 4 years at the source -----
    def season_level(d):
        return 0.84 + 0.10 * sin(2 * pi * (d.timetuple().tm_yday - 60) / 365)
    drift, lvl = {}, 0.0
    for i in range(1460, -1, -1):
        d = today - timedelta(days=i)
        lvl = 0.93 * lvl + rng.normal(0, 0.022)
        drift[d] = float(np.clip(season_level(d) + lvl, 0.3, 1.02))
    rows = []

    def gauge(r, d, q, eff):
        late = rnd.random() < 0.08
        rows.append(dict(reach_id=r.id, reading_date=d, q_head_cumec=round(q, 3), q_tail_cumec=round(q * eff, 3), entered_by="demo",
                         level_m=round(r.fsd_m * (q / r.design_discharge_cumec) ** 0.6, 2), **FLAG,
                         recorded_at=datetime(d.year, d.month, d.day, 8, tzinfo=timezone.utc) + timedelta(days=3 if late else 0)))
    rotation = {(d, k): (d + k) % 3 for d in (1, 2, 3) for k in range(3)}
    for i in range(1460, -1, -1):
        d = today - timedelta(days=i)
        q = by["DBC-R1"].design_discharge_cumec * drift[d]
        gauge(by["DBC-R1"], d, q, 0.97 + rng.normal(0, 0.006))
        if i > 400:
            continue
        share = drift[d]
        for n, f in (("DBC-R2", 0.98), ("DBC-R3", 0.95)):
            gauge(by[n], d, by[n].design_discharge_cumec * share * f, 0.965 + rng.normal(0, 0.006))
        for dn in (1, 2, 3):
            reachf = (1.05, 0.98, 0.9)[dn - 1]
            for k in range(3):
                if rnd.random() < 0.02:
                    continue  # missing reading
                x = by[f"D{dn}-R{k + 1}"]
                loss = 0.77 if x.code == "D2-R3" else 0.95
                gauge(x, d, min(x.design_discharge_cumec * share * reachf * (1.03, 0.95, 0.82)[k], x.design_discharge_cumec * 1.05), loss + rng.normal(0, 0.01))
                closed = (d.toordinal() // 7) % 3 == rotation[(dn, k)] and i > 12
                for j in range(3):
                    y = by[f"D{dn}.M{k + 1}-R{j + 1}"]
                    ratio = 0.0 if closed or y.op_status == "closed" else share * reachf * (1.12, 1.02, 0.86)[k] * ((1.1, 1.12, 1.14) if k == 0 else (1.1, 1.0, 0.84))[j]
                    if (dn, k) == (2, 2) and i < 10:
                        ratio *= 0.02  # minor beyond the silted reach gets almost nothing
                    e = 0.97 + rng.normal(0, 0.008)
                    if y.code == "D1.M2-R2" and i < 2:
                        e = 0.55
                    gauge(y, d, y.design_discharge_cumec * min(ratio, 1.08), e)
    db.execute(m.GaugeReading.__table__.insert(), rows)

    # ----- wells -----
    for i in range(27):
        x, y = 1 + rnd.random() * 26, rnd.uniform(-10.5, 10.5)
        blk = 1 if x < 13 and y > -2 else 2 if y <= -2 or x < 20 else 3
        base = 4.2 + 0.28 * abs(y) + (1.8 if blk == 3 else 0) + rng.normal(0, 0.25)
        slope = {1: 0.10, 2: -0.03, 3: 0.33}[blk] + rng.normal(0, 0.03)
        if blk == 2 and abs(y) < 4.5:
            base, slope = 2.3 + rng.normal(0, 0.2), -0.05
        w = add(m.ObservationWell(code=f"OW-{i + 1:02d}", kind="piezometer" if i % 4 == 0 else "well", block_id=A[f"DEMO-BL{blk}"].id,
                                  unit_id=U[f"SEC-{blk}"].id, geom=pt((x, y))))
        db.flush()
        for yr in range(today.year - 10, today.year + 1):
            v = max(base + slope * (yr - today.year + 10) + rng.normal(0, 0.18), 0.4)
            for mo, s, dv in ((5, "pre_monsoon", 0), (11, "post_monsoon", -1.6 * min(v / 5, 1))):
                dd = date(yr, mo, 15)
                if dd <= today:
                    add(m.WaterLevel(well_id=w.id, measured_on=dd, season=s, depth_mbgl=round(max(v + dv, 0.2), 2)))

    # ----- weather, 3 years -----
    for i in range(1095, -1, -1):
        d = today - timedelta(days=i)
        ph = 2 * pi * (d.timetuple().tm_yday - 15) / 365
        tmean = 25.5 - 9.5 * cos(ph) + rng.normal(0, 1.3)
        wet = d.month in (7, 8, 9)
        rain = float(rng.gamma(0.9, 14)) if rng.random() < (0.45 if wet else 0.04) else 0.0
        dr = 8 if wet else 13
        add(m.Weather(station="Demo station", obs_date=d, lat=26.8, elevation_m=120, tmin_c=round(tmean - dr / 2, 1), tmax_c=round(tmean + dr / 2, 1),
                      rh_mean=round(float(np.clip((80 if wet else 58) + 8 * cos(ph) + rng.normal(0, 5), 20, 98)), 0),
                      wind_ms=round(float(np.clip(1.6 + rng.normal(0, 0.4), 0.3, 5)), 1),
                      solar_mj=round(float(np.clip(18 - 5 * cos(ph) - (3 if wet else 0) + rng.normal(0, 1.2), 6, 27)), 1), rain_mm=round(rain, 1)))

    # ----- parcels, holders -----
    first = ["राम पाल", "श्याम लाल", "मोहन", "सीता देवी", "गीता", "रमेश", "सुरेश", "कमला देवी", "विजय", "अनिल", "सुनीता", "राजेश"]
    P = []
    for o, x, y, d, k, j in outlets:
        for a in range(8):
            for b in range(6):
                w, h = 1.3 / 8, 2 / 6
                area = w * h * 100
                rec = area * (1 + (rnd.choice([-1, 1]) * rnd.uniform(0.07, 0.15) if rnd.random() < 0.05 else rnd.uniform(-0.02, 0.02)))
                p = add(m.Parcel(village_id=A[f"DEMO-V{d}{k + 1}"].id, khasra_no=str(j * 48 + a * 6 + b + 1), record_area_ha=round(rec, 4),
                                 khatauni_ref=f"DEMO-{d}{k + 1}{j}{a}{b}", khatauni_date=today - timedelta(days=300), valid_from=date(1950, 1, 1),
                                 unit_id=o.unit_id, geom=poly(x + a * w, y + b * h, x + (a + 1) * w, y + (b + 1) * h, True)))
                P.append((p, o, d, k, j, a, b))
    db.flush()
    for p, *_ in P:
        n = rnd.choice(first) + " (प्रदर्शन)"
        add(m.Landholder(parcel_id=p.id, name=n, name_latin=transliterate(n), father_name=rnd.choice(first) + " (प्रदर्शन)", valid_from=date(1950, 1, 1)))
    db.flush()
    links = link_parcels(db)

    # ----- crops, this season and last year's -----
    crops = {c.code: c for c in db.scalars(select(m.Crop))}
    yr, sea = season_of(today)
    mixes = {"rabi": (["wheat", "mustard", "potato", "gram"], [.62, .2, .1, .08]), "kharif": (["paddy", "maize", "bajra"], [.65, .2, .15]),
             "zaid": (["moong", "maize"], [.6, .4])}
    names, pr = mixes[sea]
    sow0 = {"rabi": date(yr, 11, 12), "kharif": date(yr, 7, 5), "zaid": date(yr, 4, 5)}[sea]
    peak = {"wheat": (7, .82), "mustard": (5, .74), "potato": (4.6, .8), "gram": (6.4, .6), "paddy": (6, .8), "maize": (4.5, .75), "bajra": (4, .62), "moong": (3.5, .65)}
    for p, o, d, k, j, a, b in P:
        cur = names[int(rng.choice(len(names), p=pr))]
        prev = cur if rnd.random() < 0.68 else rnd.choice(names)
        irr = rnd.random() < 0.88 - 0.12 * j
        for y, code, org in ((yr - 1, prev, "dcs"), (yr, cur, "dcs"), (yr, cur if rnd.random() < 0.97 else rnd.choice(names), "irrigated_record")):
            flag = irr if org == "dcs" or rnd.random() < 0.95 else not irr
            add(m.CropSurvey(parcel_id=p.id, year=y, season=sea, origin=org, crop_id=crops[code].id, area_ha=p.record_area_ha,
                             sowing_date=sow0.replace(year=y) + timedelta(days=7 * int(rng.integers(0, 3))), irrigated=flag))
        c, h = peak[cur]
        t = np.arange(10)
        nd = 0.18 + (h - 0.18 + 0.03 * (d - 2)) * np.exp(-((t - c - rng.normal(0, .35)) / 2.4) ** 2) + rng.normal(0, .045, 10)
        add(m.ParcelFeature(parcel_id=p.id, year=yr, season=sea, values=[round(float(v), 3) for v in np.r_[nd, nd * .55 - .12 + rng.normal(0, .04, 10), -14 + 6 * nd + rng.normal(0, 1, 10)]]))
    db.flush()

    # ----- SCADA sites, rates, assets, works -----
    kinds = [("DBC-R1", "headworks", (0, 0)), ("DBC-R2", "cross_regulator", (8, 0)), ("DBC-R3", "cross_regulator", (16, 0))]
    kinds += [(f"D{d}-R1", "distributary_head", (x, s * .15)) for d, x, s in ((1, 8, 1), (2, 16, -1), (3, 24, 1))]
    kinds += [(f"D{d}.M{k}-R3", "tail", (x + 3.8, s * 3 * k)) for d, x, s in ((1, 8, 1), (2, 16, -1), (3, 24, 1)) for k in (1, 2, 3)]
    kinds += [("D3-R1", "pump_house", (24.1, 1.5)), ("D1.M1-R2", "tube_well", (10, 3.3))]
    label = {"headworks": "Headworks", "cross_regulator": "Cross regulator", "distributary_head": "Distributary head", "tail": "Tail gauge", "pump_house": "Pump house", "tube_well": "Tube well"}
    for i, (rc, kd, p) in enumerate(kinds, 1):
        r = by[rc]
        q = r.design_discharge_cumec
        gate = kd in ("headworks", "cross_regulator", "distributary_head")
        eq = {"SURVEY": 1, "RTU": 1, "FLOW": 1, "LEVEL": 1 + gate, **({"GATEPOS": 2, "MOTOR": 2, "CIVIL": 1, "HMI": 1} if gate else {})}
        add(m.ScadaSite(code=f"SC-{i:02d}", name=f"{label[kd]}, {rc}", kind=kd, reach_id=r.id, unit_id=r.unit_id, stage=1 if i <= 8 else 0, equipment=eq,
                        limits={"flow": [0, round(1.2 * q, 2)], "level": [0, round(1.4 * r.fsd_m, 2)], "gate": [0, 110]}, geom=pt(p),
                        factors={"discharge": round(min(q / 3.9 * 10, 10), 1), "cca": round(min((r.cca_ha or 0) / 702, 10), 1), "gap": rnd.randint(3, 9), "tail_shortage": 9 if kd == "tail" else rnd.randint(2, 6),
                                 "losses": rnd.randint(2, 8), "structure_condition": rnd.randint(4, 9), "power_network": rnd.randint(3, 9), "access_security": rnd.randint(3, 9)}))
    for x in db.scalars(select(m.RateItem)):
        if x.rate_inr is None:
            x.rate_inr = {"SURVEY": 60000, "RTU": 240000, "FLOW": 420000, "LEVEL": 90000, "GATEPOS": 45000, "MOTOR": 780000, "CIVIL": 350000, "HMI": 260000}[x.code]
            x.om_percent, x.is_synthetic, x.source = 6, True, SRC
    for i, (rc, kd, nm, ha) in enumerate((("DBC-R1", "gate", "Headworks gate 1", 7020), ("DBC-R1", "gate", "Headworks gate 2", 7020), ("DBC-R2", "gate", "Cross regulator 1 gate", 4680), ("DBC-R3", "gate", "Cross regulator 2 gate", 2340),
                                           ("D3-R1", "pump", "Pump canal unit 1", 1170), ("D3-R1", "pump", "Pump canal unit 2", 1170), ("D3-R1", "motor", "Pump canal motor 1", 1170), ("D3-R1", "transformer", "Pump canal transformer", 2340),
                                           ("D1.M1-R2", "tube_well", "State tube well 1", 60), ("D2.M3-R3", "tube_well", "State tube well 2", 60), ("DBC-R1", "sensor", "Headworks level sensor", 7020)), 1):
        r = by[rc]
        s = add(m.Asset(code=f"AS-{i:03d}", kind=kd, name=nm, reach_id=r.id, unit_id=r.unit_id, installed_on=date(today.year - rnd.randint(3, 15), 4, 1), last_pm=today - timedelta(days=rnd.randint(20, 260)),
                        running_hours=rnd.randint(900, 14000) if kd in ("pump", "motor", "tube_well") else 0, energy_kwh=rnd.randint(9000, 210000) if kd in ("pump", "tube_well") else 0, command_ha=ha))
        db.flush()
        for back, hrs in ((rnd.randint(35, 60), rnd.randint(8, 90)), (rnd.randint(90, 160), rnd.randint(8, 90))):
            t0 = datetime.now(timezone.utc) - timedelta(days=back)
            add(m.WorkOrder(asset_id=s.id, unit_id=r.unit_id, kind="breakdown", description="Demo breakdown record", opened_at=t0, closed_at=t0 + timedelta(hours=hrs), status="closed", closure_note="Demo repair", created_by="demo"))
        if i in (5, 10):
            s.status = "breakdown"
            add(m.WorkOrder(asset_id=s.id, unit_id=r.unit_id, kind="breakdown", description="Demo: motor winding fault", opened_at=datetime.now(timezone.utc) - timedelta(days=3, hours=5), due_on=today + timedelta(days=2), created_by="demo"))
    for n, (nm, sec, cost, sp, ph) in enumerate((("Lining of D1 km 0 to 3", "SEC-1", 21e6, 13e6, 66), ("Desilting of D2 tail", "SEC-2", 6e6, 1.5e6, 20), ("Regulator repair, D3", "SEC-3", 9e6, 8.2e6, 95))):
        add(m.Work(name=f"Demo work: {nm}", unit_id=U[sec].id, sanctioned_inr=cost, spent_inr=sp, physical_pct=ph, as_of=today - timedelta(days=5)))
    # existing roster: fixed weekly turns, for comparison with the optimiser
    for (d, k), turn in rotation.items():
        for i in range(-10, 21):
            dd = today + timedelta(days=i)
            op = (dd.toordinal() // 7) % 3 != turn
            add(m.Roster(plan_id=None, canal_code=f"D{d}.M{k + 1}", roster_date=dd, is_open=op, discharge_cumec=0.34 if op else 0, unit_id=U[f"SEC-{d}"].id))
    for code, base, tgt in (("TAIL_FEED", 40, 90), ("POTENTIAL", 70, 85), ("SUPPLY_DEMAND", 0.7, 1), ("CONVEYANCE", 88, 95), ("EQUITY", 0.7, 0.9), ("ROSTER", 75, 95), ("GW_CHANGE", 0.15, 0),
                            ("ASSET_AVAIL", 90, 95), ("MTTR", 60, 48), ("COMPLETENESS", 80, 98), ("TIMELINESS", 75, 95)):
        k = db.get(m.KpiDefinition, code)
        k.baseline, k.target, k.is_synthetic, k.source = base, tgt, True, SRC
    src = db.scalar(select(m.DataSource).where(m.DataSource.code == "scada"))
    src.mode, src.enabled, src.schedule_minutes, src.is_synthetic = "simulator", True, 15, True

    # ----- users: one shared generated password, to be changed or removed before real use -----
    o_code = "D1.M1-O1"
    users = [("demo.ce", "Demo Chief Engineer", "chief_engineer", "Z-DEMO"), ("demo.sec", "Demo Secretariat", "secretariat", "UP"), ("demo.ee1", "Demo Executive Engineer 1", "executive_engineer", "DIV-1"),
             ("demo.ee2", "Demo Executive Engineer 2", "executive_engineer", "DIV-2"), ("demo.je1", "Demo Junior Engineer 1", "junior_engineer", "SEC-1"), ("demo.rev1", "Demo Revenue Staff", "revenue_staff", "DIV-1"),
             ("demo.me", "Demo M&E Analyst", "me_analyst", "C-DEMO"), ("demo.scada", "Demo Control Room", "scada_operator", "C-DEMO"), ("demo.wua", "Demo Water User Association", "wua", "SEC-1")]
    h = hasher.hash(password)
    for un, fn, role, uc in users:
        db.add(m.User(username=un, full_name=fn, role=role, unit_id=(U.get(uc) or root).id, password_hash=h, must_change_password=False,
                      outlet_id=db.scalar(select(m.Outlet.id).where(m.Outlet.code == o_code)) if role == "wua" else None))
    db.flush()
    run = compute_demand(db, ci, today, 10, DemandParams(), "demo")
    return {"reaches": len(R), "outlets": len(outlets), "parcels": len(P), "links": links, "demand_run": run.id, "users": [u[0] for u in users]}
