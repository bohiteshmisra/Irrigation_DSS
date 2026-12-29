"""Read-only connectors. Each feeds the same validation as a file import, so a manual upload always remains possible."""
import asyncio
import csv
import io
import json
import os
import time
import urllib.error
import urllib.request
from datetime import timedelta

from sqlalchemy import select

from .engine.simulator import simulate
from .importing import KINDS, commit, stage, store_telemetry
from .models import CanalReach, DataSource, IrrigationUnit, ScadaSite, Telemetry
from .security import audit, now

RETRIES = 3


def fetch_rest(cfg: dict, opener=urllib.request.urlopen, pause=2.0) -> list[dict]:
    """GET a JSON list. cfg: url, secret_env, header, records_path, fields {our column: their field}."""
    req = urllib.request.Request(cfg["url"], headers={"Accept": "application/json"})
    if cfg.get("secret_env"):
        secret = os.environ.get(cfg["secret_env"])
        if not secret:
            raise RuntimeError(f"Environment variable {cfg['secret_env']} is not set")
        req.add_header(cfg.get("header", "Authorization"), secret)
    for k in range(RETRIES):
        try:
            with opener(req, timeout=60) as resp:
                body = json.loads(resp.read(200 * 1024 * 1024))
            break
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or k == RETRIES - 1:
                raise RuntimeError(f"The source answered {e.code}") from e
        except (OSError, ValueError) as e:
            if k == RETRIES - 1:
                raise RuntimeError(f"The source could not be read: {type(e).__name__}") from e
        time.sleep(pause * 2 ** k)
    for part in filter(None, cfg.get("records_path", "").split(".")):
        body = body[part]
    f = cfg.get("fields")
    return [{k: x.get(v) for k, v in f.items()} if f else x for x in body]


def run_rest(db, s: DataSource) -> dict:
    rows = fetch_rest(s.config)
    if not rows:
        return {"rows": 0}
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(KINDS[s.kind][3]), extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    root = db.scalar(select(IrrigationUnit).where(IrrigationUnit.parent_id.is_(None)))
    b = stage(db, s.kind, f"{s.code}.csv", buf.getvalue().encode(), "connector", root.id, "/")
    b.source = f"{s.code} {s.config['url'].split('?')[0]}"[:120]
    if b.errors:
        db.commit()  # keep the error report for the operator
        raise RuntimeError(f"{len(b.errors)} rows failed validation; see import {b.id}")
    res = commit(db, b)
    b.status, b.rows = "committed", []
    audit(db, "connector", "import_committed", s.kind, batch=b.id, source=s.code, result=res)
    return res


async def read_opcua(endpoint: str, nodes: list[dict]) -> list[dict]:
    """Read current values only. This module never imports or calls an OPC UA write or method service."""
    from asyncua import Client, ua
    out = []
    async with Client(endpoint, timeout=10) as cl:
        for n in nodes:
            dv = await cl.get_node(ua.NodeId.from_string(n["node_id"])).read_data_value(raise_on_bad_status=False)
            good = dv.StatusCode is None or dv.StatusCode.is_good()
            ts = dv.SourceTimestamp or dv.ServerTimestamp
            if ts is None:
                ts = now()
            elif ts.tzinfo is None:
                ts = ts.replace(tzinfo=now().tzinfo)
            out.append({"site": n["site"], "metric": n["metric"], "ts": ts, "value": float(dv.Value.Value) if good else None})
    return out


def run_opcua(db, s: DataSource) -> dict:
    ids = dict(db.execute(select(ScadaSite.code, ScadaSite.id)).all())
    rows = asyncio.run(read_opcua(s.config["endpoint"], s.config["nodes"]))
    return store_telemetry(db, [{"site_id": ids[x["site"]], "metric": x["metric"], "ts": x["ts"], "value": x["value"]}
                                for x in rows if x["site"] in ids], f"opcua {s.code}")


def run_simulator(db, s: DataSource | None = None, days: float | None = None) -> dict:
    """Fill telemetry up to now for synthetic sites only."""
    t, tot = now().replace(second=0, microsecond=0), 0
    t = t.replace(minute=t.minute // 15 * 15)
    for site in db.scalars(select(ScadaSite).where(ScadaSite.stage >= 1, ScadaSite.is_synthetic)):
        last = db.scalar(select(Telemetry.ts).where(Telemetry.site_id == site.id).order_by(Telemetry.ts.desc()).limit(1))
        start = max(last + timedelta(minutes=15) if last else t - timedelta(days=days or 7), t - timedelta(days=30))
        steps = int((t - start).total_seconds() // 900) + 1
        if steps <= 0:
            continue
        reach = db.get(CanalReach, site.reach_id)
        # a day of run-up keeps short top-ups realistic
        sim = simulate(reach.design_discharge_cumec, reach.fsd_m or 1.0, start - timedelta(days=1), steps + 96,
                       seed=site.id * 100003 + int(start.timestamp()) // 900)[96:]
        rows = [{"site_id": site.id, "metric": k, "ts": x["ts"], "value": x[k]} for x in sim for k in ("flow", "level", "gate")]
        tot += store_telemetry(db, rows, "simulator", synthetic=True)["stored"]
    return {"stored": tot}


def run_source(db, s: DataSource) -> dict:
    """One failing source is recorded and must not affect the others."""
    code = s.code
    s.last_attempt = now()
    db.commit()
    try:
        res = {"rest": run_rest, "opcua": run_opcua, "simulator": run_simulator}[s.mode](db, s)
        s.last_success, s.last_error = now(), None
        db.commit()
        return res
    except Exception as e:
        db.rollback()
        s = db.scalar(select(DataSource).where(DataSource.code == code))
        s.last_error = f"{type(e).__name__}: {e}"[:500]
        db.commit()
        return {"error": s.last_error}
