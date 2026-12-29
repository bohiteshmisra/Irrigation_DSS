"""Authentication, role and jurisdiction checks, and the tamper-evident audit log."""
import hashlib
import json
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AuditLog, IrrigationUnit, User, UserSession

COOKIE = "idss_session"
hasher = PasswordHasher()
DUMMY_HASH = hasher.hash("timing-equaliser")

_STAFF = {"view", "report", "alert.manage"}
ROLES: dict[str, set[str]] = {
    "secretariat": {"view", "report"},
    "chief_engineer": _STAFF | {"plan.approve", "scada.view", "scada.plan", "land.view", "demand.run", "model.approve"},
    "executive_engineer": _STAFF | {"gauge.write", "inspect.write", "asset.write", "demand.run", "plan.create",
                                    "plan.approve", "scada.view", "scada.plan", "land.view", "land.reveal",
                                    "land.review", "crop.verify", "import"},
    "junior_engineer": _STAFF | {"gauge.write", "inspect.write", "asset.write", "land.view", "scada.view"},
    "revenue_staff": {"view", "land.view", "land.reveal", "land.review", "crop.verify"},
    "me_analyst": _STAFF | {"kpi.run", "land.view", "import", "scada.plan", "scada.view", "demand.run", "model.train"},
    "scada_operator": {"view", "scada.view", "alert.manage"},
    "wua": {"wua"},
    "admin": {"view", "admin", "import", "kpi.run", "report", "model.train"},
}
PRIVILEGED = {"admin", "chief_engineer", "executive_engineer", "secretariat"}


@dataclass
class Ctx:
    user: User
    unit_path: str
    unit_name: str
    perms: set[str]
    session: UserSession


def now() -> datetime:
    return datetime.now(timezone.utc)


def fernet() -> Fernet:
    key = settings().secret_key
    if not key:
        raise RuntimeError("IDSS_SECRET_KEY is not set. Run: python -m app.manage generate-key")
    return Fernet(key.encode())


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check_password_policy(p: str, username: str = "") -> None:
    classes = sum([any(c.islower() for c in p), any(c.isupper() for c in p), any(c.isdigit() for c in p),
                   any(not c.isalnum() for c in p)])
    if len(p) < 12 or classes < 3 or (username and username.lower() in p.lower()):
        raise HTTPException(422, "Password needs 12+ characters, three of: lower, upper, digit, symbol; "
                                 "and must not contain the username")


def verify_password(hash_: str, p: str) -> bool:
    try:
        return hasher.verify(hash_, p)
    except (Argon2Error, InvalidHashError):
        return False


def new_session(db: Session, user: User, mfa_ok: bool) -> str:
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=token_hash(token), user_id=user.id, mfa_ok=mfa_ok))
    return token


def _load(request: Request, db: Session) -> Ctx:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Sign in required")
    hit = db.execute(select(UserSession, User, IrrigationUnit).join(User, User.id == UserSession.user_id)
                     .join(IrrigationUnit, IrrigationUnit.id == User.unit_id)
                     .where(UserSession.token_hash == token_hash(token))).first()
    s, user, unit = hit or (None, None, None)
    t = now()
    cfg = settings()
    if (not s or t - s.last_seen > timedelta(minutes=cfg.session_idle_minutes)
            or t - s.created_at > timedelta(hours=cfg.session_max_hours)):
        if s:
            db.delete(s)
            db.commit()
        raise HTTPException(401, "Session expired")
    if t - s.last_seen > timedelta(seconds=60):
        s.last_seen = t
        db.commit()
    if not user.active:
        raise HTTPException(401, "Account disabled")
    # give the connection back before the endpoint is scheduled; holding it here can starve the pool under load
    db.commit()
    return Ctx(user, unit.path, unit.name_en, ROLES[user.role], s)


def csrf(request: Request) -> None:
    # SameSite=Strict cookie plus a custom header a cross-site form cannot send
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-idss") != "1":
        raise HTTPException(403, "Missing request header")


def session_ctx(request: Request, db: Session = Depends(get_db)) -> Ctx:
    """Signed in, but MFA or a password change may still be pending."""
    csrf(request)
    return _load(request, db)


def mfa_required(user: User) -> bool:
    return user.mfa_enabled or (settings().require_mfa and user.role in PRIVILEGED)


def need(*perms: str):
    """Dependency: the user must hold at least one of the permissions."""
    def dep(c: Ctx = Depends(session_ctx)) -> Ctx:
        if mfa_required(c.user) and not c.session.mfa_ok:
            raise HTTPException(403, "MFA required")
        if c.user.must_change_password:
            raise HTTPException(403, "Password change required")
        if perms and not c.perms.intersection(perms):
            raise HTTPException(403, "Your role does not allow this")
        return c
    return dep


# ---------- jurisdiction ----------
def unit_ids(c: Ctx):
    return select(IrrigationUnit.id).where(IrrigationUnit.path.like(c.unit_path + "%"))


def scoped(stmt, model, c: Ctx):
    return stmt.where(model.unit_id.in_(unit_ids(c)))


def fetch(db: Session, model, id_: int, c: Ctx):
    """Load a record inside the user's jurisdiction. Outside it, the record does not exist for them."""
    obj = db.scalar(scoped(select(model).where(model.id == id_), model, c))
    if obj is None:
        raise HTTPException(404, "Not found in your jurisdiction")
    return obj


def in_scope(db: Session, unit_id: int | None, c: Ctx) -> IrrigationUnit:
    u = db.get(IrrigationUnit, unit_id or c.user.unit_id)
    if u is None or not u.path.startswith(c.unit_path):
        raise HTTPException(404, "Unit is outside your jurisdiction")
    return u


# ---------- audit ----------
def _audit_hash(prev: str, ts: str, username: str, action: str, target: str, detail: dict) -> str:
    body = json.dumps([prev, ts, username, action, target, detail], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def audit(db: Session, username: str, action: str, target: str = "", **detail) -> None:
    """Append to the chain in the caller's transaction, so an action and its audit row commit together."""
    detail = json.loads(json.dumps(detail, default=str))
    db.execute(text("select pg_advisory_xact_lock(726001)"))
    prev = db.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)) or "0" * 64
    ts = now().isoformat()
    db.add(AuditLog(ts=ts, username=username, action=action, target=target, detail=detail, prev_hash=prev,
                    hash=_audit_hash(prev, ts, username, action, target, detail)))
    db.flush()


def verify_audit(db: Session) -> dict:
    prev, n = "0" * 64, 0
    for r in db.scalars(select(AuditLog).order_by(AuditLog.id).execution_options(yield_per=2000)):
        if r.prev_hash != prev or r.hash != _audit_hash(prev, r.ts, r.username, r.action, r.target, r.detail):
            return {"ok": False, "broken_at": r.id, "checked": n}
        prev, n = r.hash, n + 1
    return {"ok": True, "checked": n, "last_hash": prev}


# ---------- rate limit (per worker process) ----------
_hits: dict[str, deque] = defaultdict(deque)


def rate_limited(key: str, limit: int, window: float = 60.0) -> bool:
    q, t = _hits[key], time.monotonic()
    while q and t - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(t)
    if len(_hits) > 20000:
        for k in [k for k, v in _hits.items() if not v or t - v[-1] > window]:
            _hits.pop(k, None)
    return False
