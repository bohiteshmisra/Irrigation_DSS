"""Access control, imports and end-to-end behaviour on a real PostGIS database."""
import csv
import io
import json
import re
import threading
import zipfile
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app import models as m
from tests.conftest import PW


def reach_id(db, code):
    return db.scalar(select(m.CanalReach.id).where(m.CanalReach.code == code))


# ---------- sign-in and roles ----------
def test_every_api_route_needs_sign_in(database):
    from app.main import app
    c = TestClient(app, headers={"X-IDSS": "1"})
    paths = {(meth, r.path) for r in _routes(app) for meth in r.methods if r.path.startswith("/api") and meth != "HEAD"}
    assert len(paths) > 60
    for meth, p in paths - {("POST", "/api/auth/login"), ("GET", "/api/health")}:
        res = c.request(meth, re.sub(r"\{[^}]+\}", "1", p))
        assert res.status_code == 401, (meth, p, res.status_code)


def _routes(app):
    from fastapi.routing import APIRoute

    from app.api import allocation, assets, assistant, auth, canals, crop, imports, kpi, land, ops, scada, water

    class R:
        def __init__(self, r): self.path, self.methods = "/api" + r.path, r.methods
    return [R(r) for mod in (auth, ops, canals, water, land, crop, allocation, scada, assets, kpi, imports, assistant)
            for r in mod.r.routes if isinstance(r, APIRoute)]


def test_mfa_gate_blocks_privileged_user(database):
    from app.main import app
    c = TestClient(app, headers={"X-IDSS": "1"})
    assert c.post("/api/auth/login", json={"username": "demo.ee2", "password": PW}).status_code == 200
    r = c.get("/api/canals/reaches")
    assert r.status_code == 403 and "MFA" in r.json()["detail"]


def test_lockout_and_csrf(database, login):
    from app.main import app
    c = TestClient(app, headers={"X-IDSS": "1"})
    for _ in range(5):
        assert c.post("/api/auth/login", json={"username": "demo.scada", "password": "wrong"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "demo.scada", "password": PW}).status_code == 429
    with database() as s:
        s.execute(text("update app_user set locked_until=null where username='demo.scada'"))
        s.commit()
    je = login("demo.je1")
    assert je.post("/api/canals/gauges", json={}, headers={"X-IDSS": "0"}).status_code == 403


@pytest.mark.parametrize("user,method,path,code", [
    ("demo.sec", "post", "/api/crop/demand-runs", 403), ("demo.je1", "post", "/api/allocation/plans", 403),
    ("demo.je1", "post", "/api/allocation/plans/1/decision", 403), ("demo.me", "get", "/api/users", 403),
    ("demo.sec", "get", "/api/land/parcels", 403), ("demo.scada", "get", "/api/land/parcels", 403),
    ("demo.je1", "post", "/api/land/parcels/1/reveal", 403), ("demo.je1", "get", "/api/audit", 403),
    ("demo.wua", "get", "/api/canals/reaches", 403), ("demo.wua", "get", "/api/kpi", 403), ("root", "get", "/api/land/parcels", 403)])
def test_role_limits(login, user, method, path, code):
    c = login(user)
    r = c.post(path, json={}) if method == "post" else c.get(path)
    assert r.status_code == code


# ---------- jurisdiction ----------
def test_division_sees_only_its_canals(login, db):
    codes = {x["canal_code"].split(".")[0] for x in login("demo.ee2").get("/api/canals/reaches").json()}
    assert codes == {"D3", "DBC"}
    assert len(login("demo.ce").get("/api/canals/reaches").json()) == 39
    other = reach_id(db, "D1-R1")
    ee2 = login("demo.ee2")
    for p in (f"/api/canals/reaches/{other}", f"/api/canals/reaches/{other}/trace?direction=upstream"):
        assert ee2.get(p).status_code == 404
    b = {"reach_id": other, "reading_date": str(date.today()), "q_head_cumec": 1}
    assert ee2.post("/api/canals/gauges", json=b).status_code == 404
    pid = db.scalar(select(m.Parcel.id).join(m.Outlet, m.Outlet.id == m.Parcel.outlet_id).where(m.Outlet.code == "D1.M1-O1"))
    assert ee2.get(f"/api/land/parcels/{pid}").status_code == 404
    assert ee2.post(f"/api/land/parcels/{pid}/reveal", json={"purpose": "checking a complaint"}).status_code == 404
    d1 = db.scalar(select(m.IrrigationUnit.id).where(m.IrrigationUnit.code == "DIV-1"))
    assert ee2.get(f"/api/kpi?unit_id={d1}").status_code == 404
    assert ee2.get(f"/api/kpi/report.pdf?unit_id={d1}").status_code == 404


def test_tiles_are_filtered(login):
    from math import asinh, floor, pi, radians, tan
    lon, lat, z = 80.7, 26.7, 9
    x, y = floor((lon + 180) / 360 * 2 ** z), floor((1 - asinh(tan(radians(lat))) / pi) / 2 * 2 ** z)
    full = login("demo.ce").get(f"/api/canals/tiles/reaches/{z}/{x}/{y}.mvt").content
    part = login("demo.ee2").get(f"/api/canals/tiles/reaches/{z}/{x}/{y}.mvt").content
    assert b"D1-R1" in full and b"D1-R1" not in part and b"D3-R1" in part
    assert login("demo.sec").get("/api/canals/tiles/parcels/13/1/1.mvt").status_code == 403


def test_trace(login, db):
    c = login("demo.ce")
    up = {x["code"] for x in c.get(f"/api/canals/reaches/{reach_id(db, 'D2.M2-R2')}/trace?direction=upstream").json()["reaches"]}
    assert up == {"D2.M2-R2", "D2.M2-R1", "D2-R2", "D2-R1", "DBC-R2", "DBC-R1"}
    dn = c.get(f"/api/canals/reaches/{reach_id(db, 'DBC-R1')}/trace?direction=downstream").json()
    assert len(dn["reaches"]) == 39


# ---------- land ----------
def test_owner_masking_reveal_and_audit(login, db):
    c = login("demo.rev1")
    p = c.get("/api/land/parcels?limit=1").json()
    assert "not a legal record" in p["disclaimer"]["en"]
    pid = p["rows"][0]["id"]
    real = db.scalar(select(m.Landholder.name).where(m.Landholder.parcel_id == pid))
    body = c.get(f"/api/land/parcels/{pid}").text
    assert real not in json.loads(json.dumps(body, ensure_ascii=False)) and "•••" in body
    assert c.post(f"/api/land/parcels/{pid}/reveal", json={"purpose": "x"}).status_code == 422
    r = c.post(f"/api/land/parcels/{pid}/reveal", json={"purpose": "Field verification of claim"})
    assert r.json()["holders"][0]["name"] == real
    a = db.scalar(select(m.AuditLog).where(m.AuditLog.action == "owner_revealed").order_by(m.AuditLog.id.desc()).limit(1))
    assert a.username == "demo.rev1" and a.detail["purpose"] == "Field verification of claim"


def test_owner_search_accepts_kruti_dev(login):
    r = login("demo.rev1").post("/api/land/search-owner", json={"name": "jke iky", "legacy_font": True, "purpose": "Testing name search"})
    assert r.status_code == 200 and r.json() and all("•••" in x["name"] for x in r.json())


def test_partition_checks_area(login, db):
    c = login("demo.rev1")
    p = c.get("/api/land/parcels?limit=1&offset=5").json()["rows"][0]
    a = p["record_area_ha"]
    b = {"effective_date": "2026-06-01", "reason": "Family partition", "parts": [{"khasra_no": "9001/1", "record_area_ha": round(a / 2, 4)}, {"khasra_no": "9001/2", "record_area_ha": a}]}
    assert c.post(f"/api/land/parcels/{p['id']}/partition", json=b).status_code == 422
    b["parts"][1]["record_area_ha"] = round(a - round(a / 2, 4), 4)
    new = c.post(f"/api/land/parcels/{p['id']}/partition", json=b).json()["parts"]
    old = db.get(m.Parcel, p["id"])
    assert old.valid_to == date(2026, 5, 31) and len(new) == 2
    assert db.get(m.Parcel, new[0]).valid_from == date(2026, 6, 1)


def test_area_mismatch_queue(login, db):
    r = login("demo.rev1").get("/api/land/review?kind=area_mismatch").json()
    assert r["total"] > 0 and all(abs(x["detail"]["variance_pct"]) > 5 for x in r["rows"])


# ---------- water requirement and allocation ----------
def test_demand_totals_agree_and_are_reproducible(login, db):
    c = login("demo.me")
    rid = c.post("/api/crop/demand-runs", json={"period_start": str(date.today())}).json()["id"]
    lv = {k: c.get(f"/api/crop/demand-runs/{rid}?level={k}").json()["total"]["gross_m3"] for k in ("outlet", "canal", "distributary", "unit", "crop")}
    assert max(lv.values()) == pytest.approx(min(lv.values()))
    r2 = c.post("/api/crop/demand-runs", json={"period_start": str(date.today())}).json()["id"]
    assert c.get(f"/api/crop/demand-runs/{r2}").json()["total"]["gross_m3"] == pytest.approx(lv["canal"])
    d = db.scalar(select(m.DemandResult).where(m.DemandResult.run_id == rid))
    assert d.gross_mm == pytest.approx(d.net_mm / (0.75 * 0.85 * 0.70))
    assert d.inputs["parts"][0]["eto_mm"] > 0


def test_plan_needs_approval_and_stays_in_the_portal(login, db):
    ee = login("demo.ce")
    run = login("demo.me").post("/api/crop/demand-runs", json={"period_start": str(date.today())}).json()["id"]
    ee1 = login("demo.ee1")
    assert ee1.post("/api/allocation/plans", json={"demand_run_id": run, "supply_cumec": 5}).status_code == 404  # circle-level run
    r1 = ee1.post("/api/crop/demand-runs", json={"period_start": str(date.today())}).json()["id"]
    p = ee1.post("/api/allocation/plans", json={"demand_run_id": r1, "supply_cumec": 1.8}).json()
    assert p["status"] == "proposed"
    assert db.scalar(select(func.count()).select_from(m.Roster).where(m.Roster.plan_id == p["id"])) == 0
    assert ee1.post(f"/api/allocation/plans/{p['id']}/decision", json={"decision": "approve", "reason": "short"}).status_code == 422
    full = ee1.get(f"/api/allocation/plans/{p['id']}").json()
    code = full["result"]["canals"][0]["code"]
    bad = {"decision": "approve", "reason": "Raise the first minor", "edits": {code: [99.0] * 10}}
    assert ee1.post(f"/api/allocation/plans/{p['id']}/decision", json=bad).status_code == 422
    over = {"decision": "approve", "reason": "Open everything fully", "edits": {k["code"]: [k["q_max"]] * 10 for k in full["result"]["canals"]}}
    assert "above design" in ee1.post(f"/api/allocation/plans/{p['id']}/decision", json=over).json()["detail"]
    ok = ee.post(f"/api/allocation/plans/{p['id']}/decision", json={"decision": "approve", "reason": "Fair to tail reaches"})
    assert ok.json()["status"] == "approved"
    assert db.scalar(select(func.count()).select_from(m.Roster).where(m.Roster.plan_id == p["id"])) == 10 * len(full["result"]["canals"])
    w = login("demo.wua").get("/api/allocation/my-outlet").json()
    assert w["outlet"] == "D1.M1-O1" and len(w["roster"]) == 10


# ---------- imports ----------
def upload(c, kind, name, data, **form):
    return c.post(f"/api/imports/{kind}", files={"file": (name, data)}, data=form)


HEAD = "code,canal_code,canal_type,name_en,name_hi,ch_from_km,ch_to_km,design_discharge_cumec,unit_code,is_tail,wkt\n"


def tail_end(db, code="D1.M1-R3"):
    return db.execute(select(func.st_x(m.NetworkNode.geom), func.st_y(m.NetworkNode.geom)).join(m.CanalReach, m.CanalReach.to_node_id == m.NetworkNode.id)
                      .where(m.CanalReach.code == code)).one()


def test_canal_import_reports_errors_then_connects(login, db):
    c = login("demo.ee1")
    x, y = tail_end(db)
    bad = HEAD + f'X1,X,minor,X,X,0,1,0.2,SEC-1,yes,"LINESTRING(80.1 26.1, 80.11 26.1)"\nX2,X,creek,X,X,2,1,0.2,SEC-1,yes,"LINESTRING({x} {y}, {x + .01} {y})"\n'
    r = upload(c, "canals", "a.csv", bad).json()
    assert r["status"] == "failed" and "canal_type" in r["errors"][0]["message"]
    r = upload(c, "canals", "a.csv", bad.split("\n")[0] + "\n" + bad.split("\n")[1]).json()
    assert any("separate starting points" in e["message"] for e in r["errors"])
    good = HEAD + f'X1,D1.M1X,minor,Extension,विस्तार,0,1,0.2,SEC-1,yes,"LINESTRING({x} {y}, {x + .01} {y})"\n'
    r = upload(c, "canals", "a.csv", good).json()
    assert r["status"] == "validated", r
    assert reach_id(db, "X1") is None  # nothing saved before commit
    assert c.post(f"/api/imports/batches/{r['id']}/commit").json()["new"] == 1
    up = c.get(f"/api/canals/reaches/{reach_id(db, 'X1')}/trace?direction=upstream").json()
    assert "D1.M1-R3" in {z["code"] for z in up["reaches"]}
    out = HEAD + f'X9,X,minor,X,X,0,1,0.2,SEC-3,yes,"LINESTRING({x} {y}, {x + .01} {y})"\n'
    assert "outside your jurisdiction" in upload(c, "canals", "a.csv", out).json()["errors"][0]["message"]


@pytest.mark.parametrize("ext,driver", [(".geojson", "GeoJSON"), (".gpkg", "GPKG"), (".zip", "ESRI Shapefile"), (".kml", "KML"), (".dxf", "DXF")])
def test_spatial_formats(login, db, tmp_path, ext, driver):
    import numpy as np
    import pyogrio.raw
    import shapely
    from pyproj import Transformer
    x, y = tail_end(db, "D1.M2-R3")
    line = np.array([[x, y], [x + 0.01, y]])
    crs = "EPSG:4326"
    if ext in (".gpkg", ".zip", ".dxf"):  # projected input must be converted
        t = Transformer.from_crs(4326, 32644, always_xy=True)
        line, crs = np.c_[t.transform(line[:, 0], line[:, 1])], "EPSG:32644"
    g = shapely.to_wkb(np.array([shapely.LineString(line)]))
    f = tmp_path / ("c.shp" if ext == ".zip" else "c" + ext)
    fields = {".dxf": ["Layer"], ".kml": ["Name"]}.get(ext, ["code"])
    pyogrio.raw.write(f, g, [np.array(["Y1"], dtype=object)], fields, geometry_type="LineString", crs=None if ext == ".dxf" else crs, driver=driver)
    data = f.read_bytes()
    if ext == ".zip":
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for p in tmp_path.glob("c.*"):
                z.write(p, p.name)
        data = b.getvalue()
    attrs = HEAD.replace(",wkt", "") + "Y1,Y,minor,Y,Y,0,1,0.2,SEC-1,yes\n"
    form = {"epsg": "32644"} if ext == ".dxf" else {}
    c = login("demo.ee1")
    if ext == ".dxf":
        assert "EPSG" in c.post("/api/imports/canals", files={"file": ("c.dxf", data)}).json()["detail"]
    r = c.post("/api/imports/canals", files={"file": ("c" + ext, data), "attributes": ("a.csv", attrs)}, data=form)
    assert r.status_code == 200 and r.json()["status"] == "validated", r.text


def test_parcel_import_bigha_aadhaar_and_links(login, db):
    c = login("demo.ee1")
    o = db.execute(select(func.st_xmin(func.box2d(m.Outlet.command_geom)), func.st_x(func.st_centroid(m.Outlet.command_geom)), func.st_y(func.st_centroid(m.Outlet.command_geom)))
                   .where(m.Outlet.code == "D1.M1-O2")).one()
    x, y = o[1], o[2]
    wkt = f'"POLYGON(({x} {y},{x + .001} {y},{x + .001} {y + .001},{x} {y + .001},{x} {y}))"'
    r = upload(c, "parcels", "p.csv", f"village_lgd,khasra_no,area,area_unit,wkt\nDEMO-V11,T-1,4,bigha,{wkt}\n").json()
    assert r["status"] == "validated", r
    c.post(f"/api/imports/batches/{r['id']}/commit")
    p = db.scalar(select(m.Parcel).where(m.Parcel.khasra_no == "T-1"))
    assert p.record_area_ha == pytest.approx(4 * 0.2529) and p.map_area_ha == pytest.approx(1.1, abs=0.05)
    assert db.get(m.Outlet, p.outlet_id).code == "D1.M1-O2" and not p.is_synthetic
    r = upload(c, "landholders", "h.csv", "village_lgd,khasra_no,name,contact\nDEMO-V11,T-1,राम,2345 6789 0123\n").json()
    assert "Aadhaar" in r["errors"][0]["message"]
    r = upload(c, "landholders", "h.csv", "village_lgd,khasra_no,name,aadhaar_no\nDEMO-V11,T-1,राम,1\n").json()
    assert "Aadhaar" in r["errors"][0]["message"]
    r = upload(c, "landholders", "h.csv", "village_lgd,khasra_no,name\nDEMO-V11,T-1,eksgu yky\n", legacy_font="true").json()
    c.post(f"/api/imports/batches/{r['id']}/commit")
    assert db.scalar(select(m.Landholder.name).where(m.Landholder.parcel_id == p.id)) == "मोहन लाल"
    assert upload(login("demo.ee2"), "parcels", "p.csv", "village_lgd,khasra_no,area\nDEMO-V11,T-2,1\n").json()["status"] == "failed"
    assert upload(c, "weather", "w.csv", "station\nx\n").status_code == 403


def test_all_templates_match_builders(login):
    c = login("root")
    for k in c.get("/api/imports/kinds").json():
        t = c.get(f"/api/imports/template/{k['kind']}.csv")
        assert set(x["name"] for x in k["columns"]) <= set(next(csv.reader(io.StringIO(t.content.decode("utf-8-sig")))))


# ---------- telemetry ----------
def test_raw_telemetry_and_audit_cannot_change(db):
    for q in ("update telemetry set value=1", "delete from telemetry", "update audit_log set username='x'", "delete from audit_log", "truncate audit_log"):
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(q))
        db.rollback()
    flags = set(db.scalars(select(m.Telemetry.quality_status).distinct()))
    assert "good" in flags and len(flags) > 1


def test_audit_chain_detects_tampering(login, db):
    c = login("root")
    assert c.get("/api/audit/verify").json()["ok"]
    from app.security import verify_audit
    db.execute(text("alter table audit_log disable trigger audit_append_only"))
    db.execute(text("update audit_log set username='someone' where id=(select min(id)+1 from audit_log)"))
    assert verify_audit(db)["ok"] is False
    db.rollback()


def test_opcua_connector_reads_only(db):
    import asyncio

    from asyncua import Server

    from app.connectors import read_opcua

    async def go():
        s = Server()
        await s.init()
        s.set_endpoint("opc.tcp://127.0.0.1:48555/")
        n = await s.nodes.objects.add_variable(await s.register_namespace("t"), "flow", 3.25)
        async with s:
            return await read_opcua("opc.tcp://127.0.0.1:48555/", [{"node_id": n.nodeid.to_string(), "site": "SC-01", "metric": "flow"}])
    r = asyncio.run(go())
    assert r[0]["value"] == 3.25


def test_no_code_path_writes_to_field_equipment():
    src = "\n".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parents[1] / "app").rglob("*.py"))
    for bad in ("write_value", "write_attribute", "call_method", "set_value(", "publish(", "pymodbus", "dnp3"):
        assert bad not in src, bad


def test_rest_connector_retries_and_isolates_failure(db):
    from app.connectors import fetch_rest, run_source
    hits = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(1)
            self.send_response(503 if len(hits) < 3 else 200)
            self.end_headers()
            if len(hits) >= 3:
                self.wfile.write(json.dumps({"data": {"rows": [{"w": "OW-01", "d": "2026-10-01"}]}}).encode())

        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    r = fetch_rest({"url": f"http://127.0.0.1:{srv.server_port}/", "records_path": "data.rows", "fields": {"well_code": "w", "measured_on": "d"}}, pause=0)
    srv.shutdown()
    assert r == [{"well_code": "OW-01", "measured_on": "2026-10-01"}] and len(hits) == 3
    s = db.scalar(select(m.DataSource).where(m.DataSource.code == "weather"))
    s.mode, s.config = "rest", {"url": "https://127.0.0.1:1/", "secret_env": "NOT_SET_ANYWHERE"}
    db.commit()
    assert "NOT_SET_ANYWHERE" in run_source(db, s)["error"]


# ---------- KPIs, reports, alerts, assistant ----------
def test_kpis_match_hand_calculation(login, db):
    r = {x["code"]: x for x in login("demo.ce").get("/api/kpi").json()["rows"]}
    a, b = date.today() - timedelta(days=9), date.today()
    fed = tot = 0
    qh = qt = 0.0
    for x in db.scalars(select(m.CanalReach)):
        g = db.scalars(select(m.GaugeReading).where(m.GaugeReading.reach_id == x.id, m.GaugeReading.reading_date.between(a, b))).all()
        qh += sum(k.q_head_cumec for k in g)
        qt += sum(k.q_tail_cumec for k in g)
        if x.is_tail:
            head = db.scalar(select(m.CanalReach).where(m.CanalReach.canal_code == x.canal_code).order_by(m.CanalReach.ch_from_km).limit(1))
            hq = {k.reading_date: k.q_head_cumec for k in db.scalars(select(m.GaugeReading).where(m.GaugeReading.reach_id == head.id))}
            due = set(db.scalars(select(m.Roster.roster_date).where(m.Roster.canal_code == x.canal_code, m.Roster.is_open)))
            v = [k.q_head_cumec for k in g if hq.get(k.reading_date, 9) >= 0.05 * head.design_discharge_cumec or k.reading_date in due]
            if v:
                tot += 1
                fed += sum(v) / len(v) >= 0.9 * x.design_discharge_cumec
    assert r["TAIL_FEED"]["value"] == pytest.approx(100 * fed / tot, abs=1e-3)
    assert r["CONVEYANCE"]["value"] == pytest.approx(100 * qt / qh, abs=1e-3)
    assert r["PHYSICAL"]["value"] == pytest.approx((66 * 21 + 20 * 6 + 95 * 9) / 36, abs=1e-3)
    assert r["FINANCIAL"]["value"] == pytest.approx(100 * (13 + 1.5 + 8.2) / 36, abs=1e-3)
    assert r["PRODUCTIVITY"]["value"] is None and "No yield" in r["PRODUCTIVITY"]["note"]
    assert 0 < r["ASSET_AVAIL"]["value"] < 100 and r["SUPPLY_DEMAND"]["value"] > 0


@pytest.mark.parametrize("lang", ["en", "hi"])
@pytest.mark.parametrize("fmt,sig", [("pdf", b"%PDF"), ("docx", b"PK"), ("xlsx", b"PK")])
def test_reports_carry_demo_label(login, lang, fmt, sig):
    r = login("demo.ce").get(f"/api/kpi/report.{fmt}?lang={lang}&kind=division")
    assert r.status_code == 200 and r.content.startswith(sig)
    label = "DEMO DATA" if lang == "en" else "प्रदर्शन डेटा"
    if fmt == "docx":
        z = zipfile.ZipFile(io.BytesIO(r.content))
        assert any(label in z.read(n).decode() for n in z.namelist() if "header" in n)
    if fmt == "xlsx":
        import openpyxl
        assert all(label in ws["A1"].value for ws in openpyxl.load_workbook(io.BytesIO(r.content)))


def test_evaluation_difference(login, db):
    u = dict(db.execute(select(m.IrrigationUnit.code, m.IrrigationUnit.id)).all())
    t = date.today()
    q = (f"code=CONVEYANCE&with_unit={u['DIV-1']}&without_unit={u['DIV-2']}&before_start={t - timedelta(60)}&before_end={t - timedelta(41)}"
         f"&after_start={t - timedelta(20)}&after_end={t}")
    r = login("demo.ce").get(f"/api/kpi/evaluate?{q}").json()
    assert r["difference"] == pytest.approx(r["change_with"] - r["change_without"], abs=1e-3)


def test_roadmap_scenario_and_exports(login):
    c = login("demo.me")
    b = {"n_sites": 8, "years": 1, "stages": [0, 1], "saving_low": .03, "saving_high": .08, "value_per_m3": 1.5}
    i = c.post("/api/scada/scenarios", json={"name": "8 sites in one year", **b}).json()["id"]
    c.post("/api/scada/scenarios", json={"name": "All sites over 3 years", **b, "n_sites": 17, "years": 3})
    s = {x["id"]: x for x in c.get("/api/scada/scenarios").json()}[i]
    assert len(s["result"]["sites"]) == 8 and s["result"]["economics"]["high"]["bcr"] >= s["result"]["economics"]["low"]["bcr"]
    assert sum(x["amount_inr"] for x in s["result"]["boq"]) == pytest.approx(s["result"]["capex_inr"])
    for f in ("docx", "xlsx"):
        assert c.get(f"/api/scada/scenarios/{i}/export.{f}").content[:2] == b"PK"


def test_alerts_open_once_and_close_with_note(login, db):
    from app.alerting import evaluate
    evaluate(db)
    db.commit()
    n = db.scalar(select(func.count()).select_from(m.Alert))
    assert evaluate(db)["new"] == 0 and db.scalar(select(func.count()).select_from(m.Alert)) == n > 5
    db.commit()
    kinds = set(db.scalars(select(m.Alert.rule_code)))
    assert {"TAIL", "LOSS", "BREACH", "FALLING"} <= kinds
    c = login("demo.je1")
    a = c.get("/api/alerts").json()["rows"][0]
    assert c.post(f"/api/alerts/{a['id']}/close", json={"note": ""}).status_code == 422
    assert c.post(f"/api/alerts/{a['id']}/close", json={"note": "Checked on site"}).status_code == 200


def test_assistant_respects_jurisdiction(login):
    ee2 = login("demo.ee2")
    r = ee2.post("/api/assistant/ask", json={"question": "Which minors in Demo Division 1 had no tail supply last week?"}).json()
    assert r["refused"] and r["records"] == []
    for q in ("Is canal D1.M2 short at the tail?", "प्रदर्शन खण्ड 1 में टेल की स्थिति क्या है?"):
        assert ee2.post("/api/assistant/ask", json={"question": q}).json().get("refused")
    r = ee2.post("/api/assistant/ask", json={"question": "Which minors in my division had low tail supply last week?"}).json()
    assert r["records"] and all(x["reach"].startswith("D3") for x in r["records"]) and r["source"] == "gauge_reading"
    r = login("demo.ee1").post("/api/assistant/ask", json={"question": "Which minors in my division had no tail supply last week?"}).json()
    assert {x["reach"] for x in r["records"]} == {"D2.M3-R3"}
    r = ee2.post("/api/assistant/ask", json={"question": "Who will win the match?"}).json()
    assert r["records"] == [] and r["intent"] is None


def test_models_are_gated(login, db):
    from app.api.crop import season_of
    from app.ml import classify_crops, train_crop, train_supply, train_water_table
    y, s = season_of(date.today())
    t = train_crop(db, y, s)
    assert t.beats_baseline == (t.metrics["macro_f1"] > t.baseline_metrics["macro_f1"])
    assert (t.status == "candidate") == t.beats_baseline
    train_supply(db), train_water_table(db)
    bad = m.ModelVersion(use_case="supply_forecast", version="x", training_period="", metrics={}, baseline_metrics={}, beats_baseline=False, status="rejected")
    db.add(bad)
    db.commit()
    assert login("demo.ce").post(f"/api/models/{bad.id}/approve").status_code == 409
    assert classify_crops(db, y, s, "t") > 1000
    db.commit()
    assert login("demo.rev1").get("/api/crop/mismatches").json()["total"] > 0


def test_surface_and_public_health(login, database):
    s = login("demo.ce").get("/api/water/surface").json()
    assert s["info"]["method"] in ("kriging", "idw") and s["info"]["loo_rmse_m"] > 0 and s["geojson"]["features"]
    from app.main import app
    assert set(TestClient(app).get("/api/health").json()) == {"status", "database", "worker_seen"}


def test_offline_inspection_sync_is_idempotent(login, db):
    b = {"client_uuid": "abc-12345678", "reach_id": reach_id(db, "D1.M3-R3"), "inspected_at": "2026-12-01T10:00:00Z", "condition": "poor", "op_status": "silted",
         "photo_base64": "data:image/png;base64,iVBORw0KGgo="}
    c = login("demo.je1")
    assert c.post("/api/canals/inspections", json=b).json() == {"ok": True}
    assert c.post("/api/canals/inspections", json=b).json()["duplicate"]
    assert c.post("/api/canals/inspections", json={**b, "client_uuid": "other-123456", "photo_base64": "PHNjcmlwdD4="}).status_code == 422
    db.expire_all()
    assert db.get(m.CanalReach, b["reach_id"]).op_status == "silted"


def test_worker_runs_and_records_failure(db):
    from app.worker import run_next
    db.add_all([m.Job(kind="housekeeping"), m.Job(kind="train_model", params={"use_case": "nope"})])
    db.commit()
    while run_next():
        pass
    db.expire_all()
    st = {j.kind: j.status for j in db.scalars(select(m.Job).order_by(m.Job.id))}
    assert st["housekeeping"] == "done" and st["train_model"] == "failed"
