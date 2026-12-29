"""A real installation starts empty. Load it from files in the documented order and make a plan."""
import os
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app import models as m
from app.api.allocation import build_canals
from app.api.crop import compute_demand, season_of
from app.engine.allocation import Params, solve
from app.engine.demand import DemandParams
from app.importing import commit, stage
from app.seed import seed


@pytest.fixture
def empty(database):
    """The migrated tables in a separate schema-free copy: a transaction on emptied tables that is rolled back."""
    eng = create_engine(os.environ["IDSS_DATABASE_URL"])
    with eng.connect() as conn:
        tr = conn.begin()
        conn.execute(text("alter table audit_log disable trigger all"))
        names = ", ".join(t.name for t in m.Base.metadata.sorted_tables)
        conn.execute(text(f"truncate {names} restart identity cascade"))
        with Session(conn, expire_on_commit=False, join_transaction_mode="create_savepoint") as db:
            seed(db)
            yield db
        tr.rollback()
    eng.dispose()


def load(db, kind, csv):
    b = stage(db, kind, "f.csv", csv.encode(), "t", 1, "/")
    assert b.status == "validated", b.errors
    return commit(db, b)


def test_empty_system_to_roster(empty):
    db = empty
    y, s = season_of(date.today())
    load(db, "admin_units", "level,lgd_code,name_en,name_hi,parent_lgd\nstate,S,UP,U,\ndistrict,D,D,D,S\nvillage,V,V,V,D\n")
    load(db, "irrigation_units", "level,code,name_en,name_hi,parent_code\ndivision,DV,Div,D,UP\nsection,SX,Sec,S,DV\n")
    assert db.scalar(select(m.IrrigationUnit.path).where(m.IrrigationUnit.code == "SX")) == "/1/2/3/"
    load(db, "unit_map", "unit_code,lgd_code\nSX,V\n")
    load(db, "area_units", "district_lgd,unit,hectares\nD,bigha,0.25\n")
    load(db, "canals", "code,canal_code,canal_type,name_en,name_hi,ch_from_km,ch_to_km,design_discharge_cumec,unit_code,is_tail,cca_ha,wkt\n"
         'B-1,B,branch,B,B,0,2,2,SX,no,300,"LINESTRING(80 26,80.02 26)"\nM-1,B.M1,minor,M,M,0,2,0.5,SX,yes,300,"LINESTRING(80.02 26,80.02 26.018)"\n')
    load(db, "outlets", "code,reach_code,chainage_km,design_discharge_cumec,cca_ha,lon,lat,wkt\n"
         'O-1,M-1,1,0.2,150,80.02,26.009,"POLYGON((80.02 26,80.03 26,80.03 26.018,80.02 26.018,80.02 26))"\n')
    r = load(db, "parcels", 'village_lgd,khasra_no,area,area_unit,wkt\nV,1,40,bigha,"POLYGON((80.021 26.001,80.0242 26.001,80.0242 26.0038,80.021 26.0038,80.021 26.001))"\nV,2,1,hectare,\n')
    assert r["links"] == {"linked": 1, "total": 2}
    load(db, "weather", "station,obs_date,lat,elevation_m,tmin_c,tmax_c,rain_mm\n" + "".join(f"S,{date.today() - timedelta(days=i)},26,100,9,24,0\n" for i in range(400)))
    crop, sow = {"rabi": ("wheat", f"{y}-11-01"), "kharif": ("maize", f"{y}-06-01"), "zaid": ("moong", f"{y}-04-01")}[s]
    load(db, "crop_survey", f"village_lgd,khasra_no,year,season,origin,crop_code,area_ha,sowing_date,irrigated\nV,1,{y},{s},dcs,{crop},9,{sow},yes\n")
    unit = db.scalar(select(m.IrrigationUnit).where(m.IrrigationUnit.code == "DV"))
    start = date.fromisoformat(sow) + timedelta(days=30)
    run = compute_demand(db, unit, min(start, date.today()), 10, DemandParams(), "t")
    assert not run.is_synthetic and "penman_monteith" not in run.params["weather_basis"]  # no wind data, so Hargreaves
    canals, cap, _ = build_canals(db, run)
    if canals:
        assert solve(canals, [1.0] * 10, cap, Params())["status"] == "optimal"
