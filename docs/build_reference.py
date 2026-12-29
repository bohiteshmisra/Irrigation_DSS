"""Regenerates DATA_DICTIONARY.md and openapi.json from the code. Run from the backend folder: python ../docs/build_reference.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.importing import KINDS  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

out = Path(__file__).parent
(out / "openapi.json").write_text(json.dumps(app.openapi(), indent=1, ensure_ascii=False), encoding="utf-8")
prov = {"source", "recorded_at", "quality_status", "is_synthetic"}
L = ["# Data dictionary", "", "Generated from `backend/app/models.py`. Do not edit by hand.", "",
     "Tables marked **P** also carry `source`, `recorded_at`, `quality_status` and `is_synthetic`.",
     "Geometry is stored in EPSG:4326. Areas are geodesic, in hectares. Discharge is in cumec.", ""]
for t in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
    p = prov <= set(t.columns.keys())
    L += [f"## {t.name}{' (P)' if p else ''}", "", "| Column | Type | Null | Key |", "|---|---|---|---|"]
    for c in t.columns:
        if p and c.name in prov:
            continue
        key = "PK" if c.primary_key else ""
        key += "".join(f" → {f.target_fullname}" for f in c.foreign_keys)
        L.append(f"| {c.name} | {str(c.type) if not hasattr(c.type, 'geometry_type') else c.type.geometry_type} | {'yes' if c.nullable else 'no'} | {key.strip()} |")
    L.append("")
L += ["# Import file columns", "", "Columns marked * are required. Files are CSV or Excel; canals, outlets and parcels also accept Shapefile (.zip), "
      "GeoPackage, KML, GeoJSON and DXF.", ""]
for k, v in KINDS.items():
    L += [f"- **{k}**: " + ", ".join(n + ("*" if q else "") for n, (_, q) in v[3].items())]
(out / "DATA_DICTIONARY.md").write_text("\n".join(L) + "\n", encoding="utf-8")
