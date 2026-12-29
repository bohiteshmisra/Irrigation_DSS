from datetime import date, datetime

from fastapi import Depends
from geoalchemy2 import WKBElement
from sqlalchemy import func, select

from ..db import Session, get_db
from ..models import Setting
from ..security import Ctx, audit, fetch, in_scope, need, now, scoped, unit_ids

SKIP = {"geom", "command_geom", "password_hash", "totp_secret"}


def row(o, *extra_skip) -> dict:
    out = {}
    for c in o.__table__.columns:
        if c.key in SKIP or c.key in extra_skip:
            continue
        v = getattr(o, c.key)
        out[c.key] = v.isoformat() if isinstance(v, (date, datetime)) else v
    return out


def get_setting(db: Session, key: str) -> dict:
    s = db.get(Setting, key)
    if s is None:
        raise RuntimeError(f"Setting {key} is missing; run migrations")
    return s.value


def page(db: Session, stmt, limit: int, offset: int):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    return total, db.scalars(stmt.limit(min(limit, 500)).offset(offset)).all()


__all__ = ["Ctx", "Depends", "Session", "WKBElement", "audit", "date", "datetime", "fetch", "func", "get_db",
           "get_setting", "in_scope", "need", "now", "page", "row", "scoped", "select", "unit_ids"]
