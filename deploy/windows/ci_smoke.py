"""End-to-end check of an installed demo portal. Usage: ci_smoke.py URL demo-users.txt [--ca file]"""
import json
import sys
from datetime import date

import httpx

url, users = sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8-sig"))
verify = sys.argv[sys.argv.index("--ca") + 1] if "--ca" in sys.argv else True
if verify is not True:
    import ssl
    verify = ssl.create_default_context(cafile=verify)


def client(name):
    c = httpx.Client(base_url=url, headers={"X-IDSS": "1"}, verify=verify, timeout=120, trust_env=False)
    assert c.get("/api/canals/reaches").status_code == 401
    c.post("/api/auth/login", json={"username": name, "password": users["password"]}).raise_for_status()
    return c


ee = client("demo.ee1")
assert len(ee.get("/api/canals/reaches").raise_for_status().json()) == 26
run = ee.post("/api/crop/demand-runs", json={"period_start": str(date.today())}).raise_for_status().json()["id"]
plan = ee.post("/api/allocation/plans", json={"demand_run_id": run, "supply_cumec": 1.2}).raise_for_status().json()
assert plan["status"] in ("proposed", "infeasible"), plan
ce = client("demo.ce")
for lang in ("en", "hi"):
    for f in ("pdf", "docx", "xlsx"):
        r = ce.get(f"/api/kpi/report.{f}?lang={lang}&kind=division").raise_for_status()
        assert len(r.content) > 5000, f
assert ce.get("/api/water/surface").raise_for_status().json()["geojson"]["features"]
assert ce.get("/api/canals/tiles/reaches/0/0/0.mvt").raise_for_status().content
assert ce.get("/").text.count('id="root"') == 1
assert any(x["metrics"] for x in ce.get("/api/scada/live").raise_for_status().json())
print("smoke test passed:", url)
