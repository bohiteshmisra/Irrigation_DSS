"""Command line tools used by the installer: python -m app.manage <command>."""
import argparse
import getpass
import json
import os
import secrets
import sys


def main():
    p = argparse.ArgumentParser(prog="app.manage")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("generate-key")
    s.add_parser("migrate")
    s.add_parser("seed")
    a = s.add_parser("create-admin")
    a.add_argument("--username", required=True)
    a.add_argument("--full-name", default="System administrator")
    s.add_parser("load-demo")
    s.add_parser("verify-audit")
    s.add_parser("check")
    o = s.add_parser("openapi")
    o.add_argument("path")
    j = s.add_parser("run-jobs")
    j.add_argument("--train", action="store_true")
    x = p.parse_args()

    if x.cmd == "generate-key":
        from cryptography.fernet import Fernet
        print(Fernet.generate_key().decode())
        return 0
    if x.cmd == "openapi":
        from .main import app
        with open(x.path, "w", encoding="utf-8") as f:
            json.dump(app.openapi(), f, indent=1, ensure_ascii=False)
        return 0
    if x.cmd == "migrate":
        from pathlib import Path

        from alembic import command
        from alembic.config import Config
        root = Path(__file__).resolve().parents[1]
        c = Config()
        c.set_main_option("script_location", str(root / "migrations"))
        command.upgrade(c, "head")
        return 0

    from sqlalchemy import select, text

    from .db import SessionLocal
    from .models import IrrigationUnit, Job, User
    from .security import audit, check_password_policy, hasher, verify_audit
    with SessionLocal() as db:
        if x.cmd == "seed":
            from .seed import seed
            seed(db)
        elif x.cmd == "create-admin":
            if db.scalar(select(User).where(User.username == x.username.lower())):
                print("User exists; nothing changed")
                return 0
            pw = os.environ.get("IDSS_ADMIN_PASSWORD") or getpass.getpass("Password for the administrator: ")
            check_password_policy(pw, x.username)
            root = db.scalar(select(IrrigationUnit).where(IrrigationUnit.parent_id.is_(None)))
            db.add(User(username=x.username.lower(), full_name=x.full_name, role="admin", unit_id=root.id, password_hash=hasher.hash(pw)))
            audit(db, "installer", "user_created", x.username.lower(), role="admin")
        elif x.cmd == "load-demo":
            from .connectors import run_simulator
            from .demo import load
            pw = os.environ.get("IDSS_DEMO_PASSWORD") or secrets.token_urlsafe(12) + "a1"
            res = load(db, pw)
            run_simulator(db, days=14)
            audit(db, "installer", "demo_loaded", users=res["users"])
            print(json.dumps({**res, "password": pw}, ensure_ascii=False))
        elif x.cmd == "verify-audit":
            r = verify_audit(db)
            print(json.dumps(r))
            return 0 if r["ok"] else 1
        elif x.cmd == "check":
            print(json.dumps({"postgis": db.execute(text("select postgis_version()")).scalar(),
                              "revision": db.execute(text("select version_num from alembic_version")).scalar(),
                              "users": len(db.scalars(select(User.id)).all())}))
        elif x.cmd == "run-jobs":
            from datetime import date

            from .api.crop import season_of
            y, sn = season_of(date.today())
            db.add_all([Job(kind="housekeeping"), Job(kind="alerts"), Job(kind="kpi_snapshot", params={"kind": "10day"})])
            if x.train:
                db.add_all([Job(kind="train_model", params={"use_case": "crop_classification", "year": y, "season": sn})]
                           + [Job(kind="train_model", params={"use_case": u}) for u in ("supply_forecast", "water_table_forecast", "flow_anomaly")])
            db.commit()
            from .worker import run_next
            while run_next():
                pass
            for q in db.scalars(select(Job).order_by(Job.id)):
                db.refresh(q)
                print(q.kind, q.params, q.status, q.error or "")
        db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
