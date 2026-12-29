"""Database-backed job queue and scheduler. Runs as its own Windows service."""
import logging
import signal
import threading
import traceback
from datetime import date, timedelta

from sqlalchemy import func, or_, select, update

from .config import settings
from .db import SessionLocal
from .models import DataSource, IrrigationUnit, Job, UserSession
from .security import now

log = logging.getLogger("idss.worker")
MAX_ATTEMPTS = 3


def job_alerts(db, p):
    from .alerting import evaluate
    return evaluate(db)


def job_train(db, p):
    from .ml import TRAINERS
    p = dict(p)
    m = TRAINERS[p.pop("use_case")](db, **p)
    return {"version": m.version, "status": m.status, "metrics": m.metrics, "baseline": m.baseline_metrics}


def job_classify(db, p):
    from .ml import classify_crops
    return {"parcels": classify_crops(db, int(p["year"]), p["season"], p["version"])}


def job_link(db, p):
    from .api.land import link_parcels
    return link_parcels(db)


def job_connector(db, p):
    from .connectors import run_source
    s = db.scalar(select(DataSource).where(DataSource.code == p["code"]))
    if not s or not s.enabled or s.mode == "file":
        raise ValueError("Unknown or disabled source")
    return run_source(db, s)


def job_kpi(db, p):
    from .api.kpi import period
    from .kpis import compute_all, has_demo
    a, b = period(p["kind"], date.today())
    return {"values": sum(compute_all(db, u, a, b, has_demo(db)) for u in db.scalars(select(IrrigationUnit)).all())}


def job_housekeeping(db, p):
    from .importing import ensure_partitions
    ensure_partitions(db, now(), now() + timedelta(days=62))
    old = now() - timedelta(hours=settings().session_max_hours)
    for s in db.scalars(select(UserSession).where(UserSession.created_at < old)):
        db.delete(s)
    return {"ok": True}


HANDLERS = {"alerts": job_alerts, "train_model": job_train, "classify_crops": job_classify, "link_parcels": job_link,
            "run_connector": job_connector, "kpi_snapshot": job_kpi, "housekeeping": job_housekeeping}


def run_next() -> bool:
    """Claim and run one job. Safe with several workers (SKIP LOCKED)."""
    with SessionLocal() as db:
        j = db.scalar(select(Job).where(Job.status == "queued", Job.run_after <= func.now()).order_by(Job.id).limit(1)
                      .with_for_update(skip_locked=True))
        if not j:
            return False
        j.status, j.started_at, j.attempts = "running", now(), j.attempts + 1
        jid, kind, params, attempts = j.id, j.kind, j.params, j.attempts
        db.commit()
    try:
        with SessionLocal() as db:
            res = HANDLERS[kind](db, params)
            db.commit()
        status, err = "done", None
    except Exception as e:
        log.error("job %s %s failed\n%s", jid, kind, traceback.format_exc())
        res, err = None, f"{type(e).__name__}: {e}"[:1000]
        status = "failed" if attempts >= MAX_ATTEMPTS or isinstance(e, (ValueError, KeyError, TypeError)) else "queued"
    with SessionLocal() as db:
        db.execute(update(Job).where(Job.id == jid).values(status=status, result=res, error=err, finished_at=now(),
                                                           run_after=now() + timedelta(minutes=2 ** attempts)))
        db.commit()
    return True


SCHEDULE = [("housekeeping", {}, 1440), ("alerts", {}, 15), ("kpi_snapshot", {"kind": "10day"}, 1440)]


def enqueue_due():
    with SessionLocal() as db:
        t = now()
        # a job left running by a stopped service is queued again
        db.execute(update(Job).where(Job.status == "running", Job.started_at < t - timedelta(hours=2)).values(status="queued"))
        due = [(k, p, n) for k, p, n in SCHEDULE]
        due += [("run_connector", {"code": s.code}, s.schedule_minutes) for s in db.scalars(
            select(DataSource).where(DataSource.enabled, DataSource.mode != "file", DataSource.schedule_minutes.is_not(None)))]
        for kind, params, minutes in due:
            last = db.scalar(select(func.max(Job.created_at)).where(Job.kind == kind, Job.params == params, Job.created_by == "system"))
            busy = db.scalar(select(func.count()).select_from(Job).where(Job.kind == kind, Job.params == params,
                                                                         or_(Job.status == "queued", Job.status == "running")))
            if not busy and (last is None or t - last >= timedelta(minutes=minutes)):
                db.add(Job(kind=kind, params=params))
        db.commit()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: stop.set())
    log.info("worker started")
    while not stop.is_set():
        try:
            enqueue_due()
            while not stop.is_set() and run_next():
                pass
        except Exception:
            log.error("worker loop error\n%s", traceback.format_exc())
        stop.wait(10)


if __name__ == "__main__":
    main()
