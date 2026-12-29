"""File imports. Every import is validated and staged first; nothing reaches the tables until it is committed."""
import csv
import hashlib
import io
import re
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import openpyxl
import pyogrio
import pyogrio.raw
import shapely
from pyproj import CRS, Geod, Transformer
from sqlalchemy import Date, DateTime, func, select, text
from sqlalchemy.dialects.postgresql import insert

from . import models as m
from .engine import qc
from .engine.hindi import krutidev_to_unicode, transliterate
from .engine.network import Network
from .security import now

GEOD = Geod(ellps="WGS84")
UP_BOUNDS = (76.9, 23.7, 84.8, 30.6)  # lon/lat box around Uttar Pradesh
SNAP_M = 15.0
MAX_ROWS = 200_000
SPATIAL_EXT = {".zip", ".gpkg", ".kml", ".geojson", ".json", ".dxf"}


# ---------- type parsing ----------
def _date(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    for f in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], f).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"'{s}' is not a date (use YYYY-MM-DD or DD-MM-YYYY)")


def _num(v):
    try:
        f = float(str(v).replace(",", ""))
    except ValueError:
        raise ValueError(f"'{v}' is not a number")
    if not np.isfinite(f):
        raise ValueError("not a finite number")
    return f


def _int(v):
    f = _num(v)
    if f != int(f):
        raise ValueError(f"'{v}' is not a whole number")
    return int(f)


def _bool(v):
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "हाँ"):
        return True
    if s in ("0", "false", "no", "n", "नहीं"):
        return False
    raise ValueError(f"'{v}' is not yes or no")


def _ts(v):
    s = v.isoformat() if isinstance(v, datetime) else str(v).strip().replace("Z", "+00:00")
    d = datetime.fromisoformat(s)
    return (d if d.tzinfo else d.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))).astimezone(timezone.utc).isoformat()


def _str(v):
    return re.sub(r"\.0$", "", str(v).strip()) if isinstance(v, float) else str(v).strip()


T = {"str": _str, "num": _num, "int": _int, "date": _date, "bool": _bool, "ts": _ts}


def one_of(*opts):
    def f(v):
        s = str(v).strip().lower().replace(" ", "_").replace("-", "_")
        if s not in opts:
            raise ValueError(f"'{v}' must be one of: {', '.join(opts)}")
        return s
    return f


def rng(lo, hi):
    def f(v):
        x = _num(v)
        if not lo <= x <= hi:
            raise ValueError(f"{x} is outside {lo} to {hi}")
        return x
    return f


# ---------- lookups with jurisdiction ----------
class Look:
    def __init__(self, db, unit_path: str):
        self.db, self.path, self._c = db, unit_path, {}

    def _map(self, name, stmt):
        if name not in self._c:
            self._c[name] = {r[0]: r[1:] for r in self.db.execute(stmt)}
        return self._c[name]

    def _scoped(self, name, model, key, code):
        U = m.IrrigationUnit
        d = self._map(name, select(getattr(model, key), model.id, U.path).join(U, U.id == model.unit_id))
        if code not in d:
            raise ValueError(f"{name} '{code}' does not exist")
        if not d[code][1].startswith(self.path):
            raise ValueError(f"{name} '{code}' is outside your jurisdiction")
        return d[code][0]

    def unit(self, code):
        d = self._map("unit", select(m.IrrigationUnit.code, m.IrrigationUnit.id, m.IrrigationUnit.path))
        if code not in d:
            raise ValueError(f"Irrigation unit '{code}' does not exist")
        if not d[code][1].startswith(self.path):
            raise ValueError(f"Unit '{code}' is outside your jurisdiction")
        return d[code][0]

    def reach(self, c): return self._scoped("Reach", m.CanalReach, "code", c)
    def well(self, c): return self._scoped("Well", m.ObservationWell, "code", c)
    def site(self, c): return self._scoped("SCADA site", m.ScadaSite, "code", c)

    def admin(self, code, level):
        d = self._map("admin", select(m.AdminUnit.lgd_code, m.AdminUnit.id, m.AdminUnit.level))
        if code not in d or (level and d[code][1] != level):
            raise ValueError(f"{(level or 'admin unit').replace('_', ' ').capitalize()} with LGD code '{code}' does not exist")
        return d[code][0]

    def crop(self, code):
        d = self._map("crop", select(m.Crop.code, m.Crop.id))
        if code.lower() not in d:
            raise ValueError(f"Crop '{code}' is not in the crop table")
        return d[code.lower()][0]

    def parcel(self, village, khasra):
        if "parcel" not in self._c:
            U = m.IrrigationUnit
            self._c["parcel"] = {(a, b): (i, p) for a, b, i, p in self.db.execute(
                select(m.AdminUnit.lgd_code, m.Parcel.khasra_no, m.Parcel.id, U.path)
                .join(m.AdminUnit, m.AdminUnit.id == m.Parcel.village_id).outerjoin(U, U.id == m.Parcel.unit_id)
                .where(m.Parcel.valid_to.is_(None)))}
        hit = self._c["parcel"].get((village, khasra))
        if not hit:
            raise ValueError(f"Parcel {khasra} in village {village} does not exist")
        if not (hit[1] or "").startswith(self.path):
            raise ValueError(f"Parcel {khasra} is outside your jurisdiction")
        return hit[0]

    def village_unit(self, village_id):
        d = self._map("vmap", select(m.UnitAdminMap.admin_unit_id, m.UnitAdminMap.irrigation_unit_id))
        return d.get(village_id, (None,))[0]

    def village_in_scope(self, village_id):
        """Below state level, a new parcel must lie in a village mapped to the user's own units."""
        u = self.village_unit(village_id)
        path = self.db.get(m.IrrigationUnit, u).path if u else ""
        if self.path.count("/") > 2 and not path.startswith(self.path):
            raise ValueError("Village is not mapped to a unit in your jurisdiction")
        return u

    def hectares(self, village_id, area, unit):
        if unit == "hectare":
            return area
        a = self.db.get(m.AdminUnit, village_id)
        while a and a.level != "district":
            a = self.db.get(m.AdminUnit, a.parent_id) if a.parent_id else None
        d = self._map("area", select(func.concat(m.AreaUnit.district_id, ":", m.AreaUnit.unit), m.AreaUnit.hectares))
        k = f"{a.id if a else 0}:{unit}"
        if k not in d:
            raise ValueError(f"No {unit} conversion is set for this district")
        return round(area * d[k][0], 6)


def point(r):
    lon, lat = r.pop("lon"), r.pop("lat")
    if not (UP_BOUNDS[0] <= lon <= UP_BOUNDS[2] and UP_BOUNDS[1] <= lat <= UP_BOUNDS[3]):
        raise ValueError(f"Location {lon}, {lat} is outside Uttar Pradesh")
    return f"SRID=4326;POINT({lon} {lat})"


def no_aadhaar(*vals):
    for v in vals:
        if v and re.search(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)", str(v)):
            raise ValueError("Looks like an Aadhaar number. Aadhaar numbers must not be uploaded")


# ---------- builders: parsed row -> model values ----------
def b_admin(r, L):
    p = r.pop("parent_lgd", None)
    new = L._c.setdefault("new_admin", set())  # parents may come earlier in the same file
    if p and p not in new:
        L.admin(p, None)
    new.add(r["lgd_code"])
    return {**r, "_parent": p}


def b_unit(r, L):
    p = r.pop("parent_code", None)
    new = L._c.setdefault("new_unit", set())
    if p and p not in new:
        L.unit(p)
    if not p and r["level"] != "state":
        raise ValueError("parent_code is required below state level")
    new.add(r["code"])
    return {**r, "_parent": p}


def b_reach(r, L):
    r["unit_id"] = L.unit(r.pop("unit_code"))
    if r["ch_to_km"] <= r["ch_from_km"]:
        raise ValueError("ch_to_km must be greater than ch_from_km")
    return r


def b_outlet(r, L):
    r["reach_id"] = L.reach(r.pop("reach_code"))
    r["unit_id"] = L.db.get(m.CanalReach, r["reach_id"]).unit_id
    r["geom"] = point(r)
    r["command_geom"] = r.pop("_geom", None)
    return r


def b_structure(r, L):
    rc = r.pop("reach_code", None)
    r["reach_id"] = L.reach(rc) if rc else None
    r["unit_id"] = L.unit(r.pop("unit_code"))
    r["geom"] = point(r)
    return r


def b_gauge(r, L):
    r["reach_id"] = L.reach(r.pop("reach_code"))
    if r["reading_date"] > date.today().isoformat():
        raise ValueError("Reading date is in the future")
    return r


def b_well(r, L):
    r["block_id"] = L.admin(r.pop("block_lgd"), "block")
    r["unit_id"] = L.unit(r.pop("unit_code"))
    r["geom"] = point(r)
    return r


def b_level(r, L):
    r["well_id"] = L.well(r.pop("well_code"))
    return r


def b_assess(r, L):
    r["block_id"] = L.admin(r.pop("block_lgd"), "block")
    return r


def b_area(r, L):
    r["district_id"] = L.admin(r.pop("district_lgd"), "district")
    return r


def b_parcel(r, L):
    no_aadhaar(r.get("khatauni_ref"), r.get("ulpin"))
    r["village_id"] = L.admin(r.pop("village_lgd"), "village")
    r["unit_id"] = L.village_in_scope(r["village_id"])
    r["record_area_ha"] = L.hectares(r["village_id"], r.pop("area"), r.pop("area_unit", None) or "hectare")
    r["valid_from"] = r.get("valid_from") or "1950-01-01"
    if r["record_area_ha"] <= 0:
        raise ValueError("Area must be above zero")
    r["geom"] = r.pop("_geom", None)
    return r


def b_holder(r, L):
    no_aadhaar(*r.values())
    r["parcel_id"] = L.parcel(r.pop("village_lgd"), r.pop("khasra_no"))
    r["name_latin"] = transliterate(r["name"])
    r["valid_from"] = r.get("valid_from") or "1950-01-01"
    return r


def b_survey(r, L):
    r["parcel_id"] = L.parcel(r.pop("village_lgd"), r.pop("khasra_no"))
    r["crop_id"] = L.crop(r.pop("crop_code"))
    return r


def b_feature(r, L):
    r["parcel_id"] = L.parcel(r.pop("village_lgd"), r.pop("khasra_no"))
    r["values"] = [_num(x) for x in r["values"].split(";")]
    n = L._c.setdefault("feature_len", len(r["values"]))
    if len(r["values"]) != n:
        raise ValueError(f"Expected {n} values as in the first row")
    return r


def b_weather(r, L):
    if r["tmax_c"] < r["tmin_c"]:
        raise ValueError("tmax_c is below tmin_c")
    return r


def b_telemetry(r, L):
    r["site_id"] = L.site(r.pop("site_code"))
    return r


def b_site(r, L):
    from .engine.roadmap import FACTORS
    rc = r.pop("reach_code", None)
    r["reach_id"] = L.reach(rc) if rc else None
    r["unit_id"] = L.unit(r.pop("unit_code"))
    r["factors"] = {f: r.pop(f) for f in FACTORS}
    eq = r.pop("equipment", None) or ""
    r["equipment"] = {k.strip(): _num(v) for k, v in (x.split(":") for x in eq.split(";") if ":" in x)}
    if r.get("flow_max") is not None:
        r["limits"] = {"flow": [0, r["flow_max"]], "level": [0, r.get("level_max") or 10], "gate": [0, 100]}
    r.pop("flow_max", None), r.pop("level_max", None)
    r["geom"] = point(r)
    return r


def b_asset(r, L):
    rc = r.pop("reach_code", None)
    r["reach_id"] = L.reach(rc) if rc else None
    r["unit_id"] = L.unit(r.pop("unit_code"))
    return r


def b_roster(r, L):
    codes = L._map("canal", select(m.CanalReach.canal_code, m.CanalReach.code).distinct(m.CanalReach.canal_code)
                   .order_by(m.CanalReach.canal_code, m.CanalReach.ch_from_km))
    if r["canal_code"] not in codes:
        raise ValueError(f"Canal '{r['canal_code']}' does not exist")
    r["unit_id"] = L.db.get(m.CanalReach, L.reach(codes[r["canal_code"]][0])).unit_id
    r["plan_id"] = None
    return r


def b_map(r, L):
    return {"irrigation_unit_id": L.unit(r["unit_code"]), "admin_unit_id": L.admin(r["lgd_code"], None)}


def b_work(r, L):
    r["unit_id"] = L.unit(r.pop("unit_code"))
    return r


COND = one_of("good", "fair", "poor", "unknown")
SEASON = one_of("kharif", "rabi", "zaid")
S10 = rng(0, 10)
# kind: (model, natural key, builder, {column: (parser, required)}, geometry type or None)
KINDS = {
    "admin_units": (m.AdminUnit, ["lgd_code"], b_admin, {
        "level": (one_of("state", "district", "tehsil", "block", "gram_panchayat", "village"), 1), "lgd_code": ("str", 1),
        "name_en": ("str", 1), "name_hi": ("str", 1), "parent_lgd": ("str", 0)}, None),
    "irrigation_units": (m.IrrigationUnit, ["code"], b_unit, {
        "level": (one_of("state", "zone", "circle", "division", "subdivision", "section"), 1), "code": ("str", 1),
        "name_en": ("str", 1), "name_hi": ("str", 1), "parent_code": ("str", 0)}, None),
    "unit_map": (m.UnitAdminMap, ["irrigation_unit_id", "admin_unit_id"], b_map, {"unit_code": ("str", 1), "lgd_code": ("str", 1)}, None),
    "canals": (m.CanalReach, ["code"], b_reach, {
        "code": ("str", 1), "canal_code": ("str", 1), "canal_type": (one_of("main", "branch", "distributary", "minor"), 1),
        "name_en": ("str", 1), "name_hi": ("str", 1), "ch_from_km": (rng(0, 1000), 1), "ch_to_km": (rng(0, 1000), 1),
        "design_discharge_cumec": (rng(0.001, 1000), 1), "unit_code": ("str", 1), "is_tail": ("bool", 1),
        "cca_ha": ("num", 0), "bed_width_m": ("num", 0), "fsd_m": ("num", 0), "bed_slope": ("num", 0), "lining": ("str", 0),
        "condition": (COND, 0), "last_desilted": ("date", 0), "conveyance_efficiency": (rng(0.3, 1), 0)}, "LineString"),
    "outlets": (m.Outlet, ["code"], b_outlet, {
        "code": ("str", 1), "reach_code": ("str", 1), "chainage_km": ("num", 1), "design_discharge_cumec": (rng(0.001, 50), 1),
        "cca_ha": (rng(0.01, 100000), 1), "potential_created_ha": ("num", 0), "lon": ("num", 1), "lat": ("num", 1)}, "Polygon"),
    "structures": (m.Structure, ["code"], b_structure, {
        "code": ("str", 1), "kind": (one_of("headworks", "regulator", "fall", "escape", "outlet", "gauge", "pump_canal", "tube_well"), 1),
        "name": ("str", 1), "reach_code": ("str", 0), "chainage_km": ("num", 0), "condition": (COND, 0), "unit_code": ("str", 1),
        "lon": ("num", 1), "lat": ("num", 1)}, None),
    "gauges": (m.GaugeReading, ["reach_id", "reading_date"], b_gauge, {
        "reach_code": ("str", 1), "reading_date": ("date", 1), "q_head_cumec": (rng(0, 1000), 1),
        "q_tail_cumec": (rng(0, 1000), 0), "level_m": (rng(0, 20), 0)}, None),
    "wells": (m.ObservationWell, ["code"], b_well, {
        "code": ("str", 1), "kind": (one_of("well", "piezometer"), 1), "block_lgd": ("str", 1), "unit_code": ("str", 1),
        "lon": ("num", 1), "lat": ("num", 1)}, None),
    "water_levels": (m.WaterLevel, ["well_id", "measured_on"], b_level, {
        "well_code": ("str", 1), "measured_on": ("date", 1), "season": (one_of("pre_monsoon", "post_monsoon", "other"), 1),
        "depth_mbgl": (rng(-2, 300), 1)}, None),
    "block_assessment": (m.BlockAssessment, ["block_id", "assessment_year"], b_assess, {
        "block_lgd": ("str", 1), "assessment_year": ("int", 1),
        "category": (one_of("safe", "semi_critical", "critical", "over_exploited", "saline"), 1)}, None),
    "area_units": (m.AreaUnit, ["district_id", "unit"], b_area, {
        "district_lgd": ("str", 1), "unit": (one_of("bigha", "biswa"), 1), "hectares": (rng(0.0001, 5), 1)}, None),
    "parcels": (m.Parcel, ["village_id", "khasra_no", "valid_from"], b_parcel, {
        "village_lgd": ("str", 1), "khasra_no": ("str", 1), "area": ("num", 1),
        "area_unit": (one_of("hectare", "bigha", "biswa"), 0), "ulpin": ("str", 0), "khatauni_ref": ("str", 0),
        "khatauni_date": ("date", 0), "valid_from": ("date", 0)}, "MultiPolygon"),
    "landholders": (m.Landholder, ["parcel_id", "name", "valid_from"], b_holder, {
        "village_lgd": ("str", 1), "khasra_no": ("str", 1), "name": ("str", 1), "father_name": ("str", 0), "contact": ("str", 0),
        "share": (rng(0.000001, 1), 0), "valid_from": ("date", 0)}, None),
    "crop_survey": (m.CropSurvey, ["parcel_id", "year", "season", "origin"], b_survey, {
        "village_lgd": ("str", 1), "khasra_no": ("str", 1), "year": ("int", 1), "season": (SEASON, 1),
        "origin": (one_of("dcs", "irrigated_record"), 1), "crop_code": ("str", 1), "area_ha": (rng(0.0001, 1000), 1),
        "sowing_date": ("date", 0), "irrigated": ("bool", 0)}, None),
    "satellite_features": (m.ParcelFeature, ["parcel_id", "year", "season"], b_feature, {
        "village_lgd": ("str", 1), "khasra_no": ("str", 1), "year": ("int", 1), "season": (SEASON, 1), "values": ("str", 1)}, None),
    "weather": (m.Weather, ["station", "obs_date"], b_weather, {
        "station": ("str", 1), "obs_date": ("date", 1), "lat": (rng(6, 38), 1), "elevation_m": (rng(-10, 5000), 1),
        "tmin_c": (rng(-15, 45), 1), "tmax_c": (rng(-5, 55), 1), "rh_mean": (rng(0, 100), 0), "wind_ms": (rng(0, 50), 0),
        "solar_mj": (rng(0, 45), 0), "rain_mm": (rng(0, 1000), 1)}, None),
    "scada_sites": (m.ScadaSite, ["code"], b_site, {
        "code": ("str", 1), "name": ("str", 1), "kind": (one_of("headworks", "cross_regulator", "distributary_head", "tail", "pump_house", "tube_well"), 1),
        "reach_code": ("str", 0), "unit_code": ("str", 1), "stage": (one_of("0", "1", "2", "3"), 0), "lon": ("num", 1), "lat": ("num", 1),
        "discharge": (S10, 1), "cca": (S10, 1), "gap": (S10, 1), "tail_shortage": (S10, 1), "losses": (S10, 1),
        "structure_condition": (S10, 1), "power_network": (S10, 1), "access_security": (S10, 1), "equipment": ("str", 0),
        "flow_max": ("num", 0), "level_max": ("num", 0)}, None),
    "telemetry": (m.Telemetry, ["site_id", "metric", "ts"], b_telemetry, {
        "site_code": ("str", 1), "metric": (one_of("flow", "level", "gate"), 1), "ts": ("ts", 1), "value": ("num", 0)}, None),
    "assets": (m.Asset, ["code"], b_asset, {
        "code": ("str", 1), "kind": (one_of("gate", "pump", "motor", "transformer", "tube_well", "sensor"), 1), "name": ("str", 1),
        "reach_code": ("str", 0), "unit_code": ("str", 1), "status": (one_of("working", "breakdown", "idle"), 0),
        "running_hours": ("num", 0), "energy_kwh": ("num", 0), "installed_on": ("date", 0), "pm_interval_days": ("int", 0),
        "last_pm": ("date", 0), "command_ha": ("num", 0)}, None),
    "roster": (m.Roster, ["plan_id", "canal_code", "roster_date"], b_roster, {
        "canal_code": ("str", 1), "roster_date": ("date", 1), "is_open": ("bool", 1), "discharge_cumec": (rng(0, 1000), 1)}, None),
    "works": (m.Work, ["name", "unit_id", "as_of"], b_work, {
        "name": ("str", 1), "unit_code": ("str", 1), "sanctioned_inr": (rng(1, 1e13), 1), "spent_inr": (rng(0, 1e13), 1),
        "physical_pct": (rng(0, 100), 1), "as_of": ("date", 1)}, None),
}
ADMIN_ONLY = {"admin_units", "irrigation_units", "unit_map", "area_units", "block_assessment", "weather"}


# ---------- reading files ----------
def read_table(name: str, data: bytes) -> list[dict]:
    if name.lower().endswith(".xlsx"):
        ws = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip().lower() for h in next(it, [])]
        rows = [dict(zip(head, r)) for r in it if any(v not in (None, "") for v in r)]
    else:
        try:
            s = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            s = data.decode("cp1252", "replace")
        rows = [{(k or "").strip().lower(): v for k, v in r.items()} for r in csv.DictReader(io.StringIO(s))]
    if not rows:
        raise ValueError("The file has no data rows")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"The file has more than {MAX_ROWS:,} rows. Split it by village or month")
    return rows


def read_spatial(name: str, data: bytes, epsg: int | None) -> list[dict]:
    """Read any supported map format into rows with '_shape' in EPSG:4326."""
    ext = Path(name).suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / ("upload" + ext)
        p.write_bytes(data)
        src = "/vsizip/" + p.as_posix() if ext == ".zip" else str(p)
        out = []
        try:
            layers = [x[0] for x in pyogrio.list_layers(src)]
        except Exception as e:
            raise ValueError(f"The map file could not be read: {e}")
        for layer in layers:
            meta, _, geoms, fields = pyogrio.raw.read(src, layer=layer)
            if geoms is None or not len(geoms):
                continue
            crs = meta.get("crs") or (f"EPSG:{epsg}" if epsg else None)
            if crs is None:
                raise ValueError("The file has no coordinate system. Give its EPSG code")
            shp = shapely.force_2d(shapely.from_wkb(geoms))
            if CRS(crs) != CRS(4326):
                tr = Transformer.from_crs(crs, 4326, always_xy=True)
                shp = shapely.transform(shp, lambda a: np.c_[tr.transform(a[:, 0], a[:, 1])])
            names = [str(f).lower() for f in meta["fields"]]
            for i, g in enumerate(shp):
                r = {n: (None if fields[k][i] is None or fields[k][i] != fields[k][i] else fields[k][i]) for k, n in enumerate(names)}
                r = {k: (v.item() if isinstance(v, np.generic) else v) for k, v in r.items()}
                if ext == ".dxf" and not r.get("code"):
                    r["code"] = r.get("layer")
                if ext == ".kml" and not r.get("code"):
                    r["code"] = r.get("name")
                out.append({**r, "_shape": g})
    if not out:
        raise ValueError("The map file has no features")
    return out


def _geometry(g, kind: str):
    if g is None or g.is_empty:
        raise ValueError("Geometry is missing")
    b = g.bounds
    if not (UP_BOUNDS[0] <= b[0] and b[2] <= UP_BOUNDS[2] and UP_BOUNDS[1] <= b[1] and b[3] <= UP_BOUNDS[3]):
        raise ValueError("Geometry lies outside Uttar Pradesh. Check the coordinate system")
    if kind == "LineString":
        if g.geom_type == "MultiLineString":
            g = shapely.line_merge(g)
        if g.geom_type != "LineString":
            raise ValueError(f"Expected one continuous line, found {g.geom_type}")
        if not g.is_simple:
            raise ValueError("The line crosses itself")
    else:
        if g.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"Expected a polygon, found {g.geom_type}")
        if not g.is_valid:
            raise ValueError("Invalid polygon: " + shapely.is_valid_reason(g))
        if kind == "Polygon" and g.geom_type == "MultiPolygon":
            if len(g.geoms) > 1:
                raise ValueError("Expected a single polygon")
            g = g.geoms[0]
        if kind == "MultiPolygon" and g.geom_type == "Polygon":
            g = shapely.MultiPolygon([g])
    return g


def _snap_nodes(db, staged, warnings, errors):
    """Join reach ends within SNAP_M metres, then check the resulting network."""
    known = [(x, y, c) for x, y, c in db.execute(select(func.st_x(m.NetworkNode.geom), func.st_y(m.NetworkNode.geom), m.NetworkNode.code))]

    def node(x, y):
        best = None
        for a, b, c in known:
            if abs(a - x) < 0.001 and abs(b - y) < 0.001:
                d = GEOD.inv(x, y, a, b)[2]
                if d <= SNAP_M and (best is None or d < best[0]):
                    best = (d, c)
        if best:
            return best[1]
        code = f"N{x:.5f}_{y:.5f}"
        known.append((x, y, code))
        return code

    for line, r, g in staged:
        r["_from"], r["_to"] = node(*g.coords[0]), node(*g.coords[-1])
        if r["_from"] == r["_to"]:
            errors.append({"row": line, "message": "Both ends of the reach are at the same node"})
        km, ch = GEOD.geometry_length(g) / 1000, r["ch_to_km"] - r["ch_from_km"]
        if abs(km - ch) > max(0.1 * ch, 0.05):
            warnings.append({"row": line, "message": f"Chainage length {ch:.2f} km differs from map length {km:.2f} km"})
    new = {r["code"] for _, r, _ in staged}
    a, b = m.NetworkNode.__table__.alias("a"), m.NetworkNode.__table__.alias("b")
    old = db.execute(select(m.CanalReach.code, a.c.code, b.c.code).join(a, a.c.id == m.CanalReach.from_node_id)
                     .join(b, b.c.id == m.CanalReach.to_node_id)).all()
    net = Network([tuple(x) for x in old if x[0] not in new] + [(r["code"], r["_from"], r["_to"]) for _, r, _ in staged])
    errors += [{"row": None, "message": p} for p in net.problems()]


def validate(db, kind: str, rows: list[dict], unit_path: str, legacy_font=False, attributes=None):
    """Return (clean rows, errors, warnings). Row numbers count the header as row 1."""
    model, key, build, cols, gtype = KINDS[kind]
    errors, warnings, clean, geoms, seen = [], [], [], [], set()
    head = set(rows[0])
    if any("aadhaar" in h or "aadhar" in h or "आधार" in h for h in head):
        return [], [{"row": 1, "message": "Remove the Aadhaar column. Aadhaar numbers must not be uploaded"}], []
    extra = {str(a.get("code") or "").strip(): a for a in attributes or []}
    L = Look(db, unit_path)
    for i, raw in enumerate(rows, 2):
        if extra:
            raw = {**raw, **{k: v for k, v in extra.get(str(raw.get("code") or "").strip(), {}).items() if v not in (None, "")}}
        r, bad = {}, []
        for c, (typ, req) in cols.items():
            v = raw.get(c)
            if v is None or str(v).strip() == "":
                if req:
                    bad.append(f"{c} is missing")
                continue
            try:
                if legacy_font and c in ("name", "father_name", "name_hi"):
                    v = krutidev_to_unicode(str(v))
                r[c] = (T[typ] if isinstance(typ, str) else typ)(v)
            except ValueError as e:
                bad.append(f"{c}: {e}")
        g = raw.get("_shape")
        if gtype and not bad:
            try:
                if g is None and raw.get("wkt"):
                    try:
                        g = shapely.from_wkt(str(raw["wkt"]))
                    except shapely.errors.GEOSException:
                        raise ValueError("wkt could not be read")
                if g is None and kind == "canals":
                    raise ValueError("Geometry is missing (map file or wkt column)")
                if g is not None:
                    g = _geometry(g, gtype)
                    r["_geom"] = "SRID=4326;" + g.wkt
            except ValueError as e:
                bad.append(str(e))
        if not bad:
            try:
                r = build(r, L)
                k = tuple(str(r.get(x)) for x in key)
                if k in seen:
                    raise ValueError("Duplicate of an earlier row")
                seen.add(k)
            except ValueError as e:
                bad.append(str(e))
        if bad:
            errors.append({"row": i, "message": "; ".join(bad)})
        else:
            if kind == "canals":
                geoms.append((i, r, g))
            clean.append(r)
    if kind == "canals" and not errors:
        _snap_nodes(db, geoms, warnings, errors)
    if kind == "gauges":
        d = dict(db.execute(select(m.CanalReach.id, m.CanalReach.design_discharge_cumec)).all())
        warnings += [{"row": None, "message": f"Reading of {r['q_head_cumec']} cumec on {r['reading_date']} is above 120% of design"}
                     for r in clean if r["q_head_cumec"] > 1.2 * d[r["reach_id"]]][:200]
    return clean, errors[:500], warnings[:500]


# ---------- commit ----------
def _coerce(model, r):
    out = {}
    for k, v in r.items():
        if k.startswith("_"):
            continue
        t = model.__table__.columns[k].type
        if isinstance(v, str) and isinstance(t, Date):
            v = date.fromisoformat(v)
        elif isinstance(v, str) and isinstance(t, DateTime):
            v = datetime.fromisoformat(v)
        elif k == "stage" and isinstance(v, str) and model is m.ScadaSite:
            v = int(v)
        out[k] = v
    return out


def _node_id(db, code):
    n = db.scalar(select(m.NetworkNode).where(m.NetworkNode.code == code))
    if not n:
        x, y = code[1:].split("_")
        n = m.NetworkNode(code=code, kind="junction", geom=f"SRID=4326;POINT({x} {y})", source="canal import")
        db.add(n)
        db.flush()
    return n.id


def ensure_partitions(db, first: datetime, last: datetime):
    y, mo = first.year, first.month
    while (y, mo) <= (last.year, last.month):
        n = (y + 1, 1) if mo == 12 else (y, mo + 1)
        db.execute(text(f"create table if not exists telemetry_{y}_{mo:02d} partition of telemetry "
                        f"for values from ('{y}-{mo:02d}-01 00:00+00') to ('{n[0]}-{n[1]:02d}-01 00:00+00')"))
        y, mo = n


def store_telemetry(db, rows: list[dict], source: str, synthetic=False) -> dict:
    """rows: site_id, metric, ts (datetime), value. Flags quality on insert; existing raw values are never changed."""
    if not rows:
        return {"stored": 0}
    groups = defaultdict(list)
    lo_ts, hi_ts = now() - timedelta(days=3660), now() + timedelta(days=1)
    dropped = 0
    for r in rows:
        if lo_ts < r["ts"] < hi_ts:
            groups[(r["site_id"], r["metric"])].append((r["ts"], r["value"]))
        else:
            dropped += 1
    if not groups:
        return {"stored": 0, "rejected_timestamps": dropped}
    ts = [t for g in groups.values() for t, _ in g]
    ensure_partitions(db, min(ts), max(ts))
    limits = {s.id: s.limits for s in db.scalars(select(m.ScadaSite))}
    out = []
    for (sid, metric), g in groups.items():
        g.sort(key=lambda t: t[0])
        for t, v, f in qc.check(g, limits[sid].get(metric, [0, 1e6]), now=now()):
            out.append({"site_id": sid, "metric": metric, "ts": t, "value": v, "quality_status": f, "source": source,
                        "is_synthetic": synthetic})
    n = 0
    for i in range(0, len(out), 5000):
        n += db.execute(insert(m.Telemetry).values(out[i:i + 5000]).on_conflict_do_nothing()).rowcount
    return {"stored": n, "duplicates": len(out) - n, "rejected_timestamps": dropped,
            "flagged": sum(x["quality_status"] != "good" for x in out)}


def commit(db, batch: m.ImportBatch) -> dict:
    kind, src = batch.kind, f"{batch.file_name[:60]} (import {batch.id})"
    model, key, _, _, _ = KINDS[kind]
    if kind == "telemetry":
        return store_telemetry(db, [_coerce(model, r) for r in batch.rows], src)
    new = 0
    for r in batch.rows:
        v = _coerce(model, r)
        if kind == "canals":
            v.update(from_node_id=_node_id(db, r["_from"]), to_node_id=_node_id(db, r["_to"]), geom=r["_geom"])
        cond = [getattr(model, k).is_(None) if v.get(k) is None else getattr(model, k) == v[k] for k in key]
        o = db.scalar(select(model).where(*cond))
        if o is None:
            o = model(**v, **({"path": "pending"} if kind == "irrigation_units" else {}))
            db.add(o)
            new += 1
        else:
            for k, x in v.items():
                setattr(o, k, x)
        o.source, o.is_synthetic, o.recorded_at, o.quality_status = src, False, now(), "validated"
        if kind in ("admin_units", "irrigation_units"):
            fld = "lgd_code" if kind == "admin_units" else "code"
            parent = db.scalar(select(model).where(getattr(model, fld) == r["_parent"])) if r["_parent"] else None
            o.parent_id = parent.id if parent else None
            if kind == "irrigation_units":
                db.flush()
                old, o.path = o.path, f"{parent.path if parent else '/'}{o.id}/"
                if old not in ("pending", o.path):  # the unit moved: carry the units below it along
                    db.flush()
                    db.execute(text("update irrigation_unit set path = :n || substr(path, :l) where path like :o and id <> :i"),
                               {"n": o.path, "l": len(old) + 1, "o": old + "%", "i": o.id})
            db.flush()
    db.flush()
    out = {"new": new, "updated": len(batch.rows) - new}
    if kind in ("parcels", "outlets", "unit_map"):
        from .api.land import link_parcels
        out["links"] = link_parcels(db)
    return out


def stage(db, kind, name, data: bytes, username, unit_id, unit_path, epsg=None, legacy_font=False, attributes=None) -> m.ImportBatch:
    ext = Path(name).suffix.lower()
    spatial = KINDS[kind][4] and ext in SPATIAL_EXT
    if not spatial and ext not in (".csv", ".xlsx"):
        raise ValueError(f"{ext or 'This file type'} is not supported for {kind}")
    rows = read_spatial(name, data, epsg) if spatial else read_table(name, data)
    clean, errors, warnings = validate(db, kind, rows, unit_path, legacy_font, attributes)
    b = m.ImportBatch(kind=kind, file_name=Path(name).name[:200], file_sha256=hashlib.sha256(data).hexdigest(), rows=[] if errors else clean,
                      errors=errors, warnings=warnings, status="failed" if errors else "validated", created_by=username,
                      unit_id=unit_id, source=name[:120], quality_status="staged")
    db.add(b)
    db.flush()
    return b
