import hashlib
from datetime import timedelta

import pyotp
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete

from ..config import settings
from ..models import IrrigationUnit, User, UserSession
from ..security import (COOKIE, DUMMY_HASH, check_password_policy, csrf, fernet, hasher, mfa_required, new_session,
                        rate_limited, session_ctx, token_hash, verify_password)
from .common import Ctx, Depends, Session, audit, get_db, now, select

r = APIRouter(prefix="/auth", tags=["auth"])


class Login(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


class Code(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


def set_cookie(resp: Response, token: str):
    resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=settings().cookie_secure, path="/",
                    max_age=settings().session_max_hours * 3600)


def fail(db: Session, u: User):
    u.failed_logins += 1
    if u.failed_logins >= 5:
        u.locked_until = now() + timedelta(minutes=15)
        u.failed_logins = 0


@r.post("/login")
def login(body: Login, request: Request, resp: Response, db: Session = Depends(get_db)):
    csrf(request)
    ip = request.client.host if request.client else "?"
    if rate_limited(f"login:{ip}", settings().login_limit_per_minute):
        raise HTTPException(429, "Too many attempts. Wait a minute.")
    u = db.scalar(select(User).where(User.username == body.username.lower()))
    ok = verify_password(u.password_hash if u else DUMMY_HASH, body.password)
    if u and u.locked_until and u.locked_until > now():
        raise HTTPException(429, "Account locked for 15 minutes after repeated failures")
    if not u or not ok or not u.active:
        if u:
            fail(db, u)
        # an unknown name may be a mistyped password, so only a fingerprint is stored
        name = u.username if u else "unknown:" + hashlib.sha256(body.username.encode()).hexdigest()[:10]
        audit(db, name, "login_failed", ip=ip)
        db.commit()
        raise HTTPException(401, "Wrong username or password")
    u.failed_logins = 0
    token = new_session(db, u, mfa_ok=False)
    audit(db, u.username, "login", ip=ip)
    db.commit()
    set_cookie(resp, token)
    return {"ok": True}


@r.post("/logout")
def logout(resp: Response, c: Ctx = Depends(session_ctx), db: Session = Depends(get_db)):
    db.execute(delete(UserSession).where(UserSession.token_hash == c.session.token_hash))
    audit(db, c.user.username, "logout")
    db.commit()
    resp.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@r.get("/me")
def me(c: Ctx = Depends(session_ctx), db: Session = Depends(get_db)):
    unit = db.get(IrrigationUnit, c.user.unit_id)
    step = None
    if mfa_required(c.user) and not c.session.mfa_ok:
        step = "mfa" if c.user.mfa_enabled else "mfa_setup"
    elif c.user.must_change_password:
        step = "password"
    return {"username": c.user.username, "full_name": c.user.full_name, "role": c.user.role,
            "perms": sorted(c.perms), "unit": {"id": unit.id, "name_en": unit.name_en, "name_hi": unit.name_hi,
                                               "level": unit.level}, "pending": step, "mfa_enabled": c.user.mfa_enabled}


@r.post("/mfa/setup")
def mfa_setup(c: Ctx = Depends(session_ctx), db: Session = Depends(get_db)):
    if c.user.mfa_enabled:
        raise HTTPException(409, "MFA is already set up. An administrator can reset it.")
    secret = pyotp.random_base32()
    c.user.totp_secret = fernet().encrypt(secret.encode()).decode()
    db.commit()
    return {"secret": secret, "uri": pyotp.TOTP(secret).provisioning_uri(c.user.username, issuer_name="Irrigation DSS")}


@r.post("/mfa/verify")
def mfa_verify(body: Code, resp: Response, c: Ctx = Depends(session_ctx), db: Session = Depends(get_db)):
    if c.user.locked_until and c.user.locked_until > now():
        raise HTTPException(429, "Account locked for 15 minutes after repeated failures")
    if not c.user.totp_secret:
        raise HTTPException(409, "Set up MFA first")
    secret = fernet().decrypt(c.user.totp_secret.encode()).decode()
    if not pyotp.TOTP(secret).verify(body.code, valid_window=1):
        fail(db, c.user)
        audit(db, c.user.username, "mfa_failed")
        db.commit()
        raise HTTPException(401, "Wrong code")
    c.user.mfa_enabled = True
    c.user.failed_logins = 0
    # rotate the session token when privileges rise
    db.execute(delete(UserSession).where(UserSession.token_hash == c.session.token_hash))
    token = new_session(db, c.user, mfa_ok=True)
    audit(db, c.user.username, "mfa_ok")
    db.commit()
    set_cookie(resp, token)
    return {"ok": True}


@r.post("/password")
def change_password(body: NewPassword, c: Ctx = Depends(session_ctx), db: Session = Depends(get_db)):
    if mfa_required(c.user) and not c.session.mfa_ok:
        raise HTTPException(403, "MFA required")
    if not verify_password(c.user.password_hash, body.current):
        fail(db, c.user)
        db.commit()
        raise HTTPException(401, "Current password is wrong")
    check_password_policy(body.new, c.user.username)
    if body.new == body.current:
        raise HTTPException(422, "Choose a different password")
    c.user.password_hash = hasher.hash(body.new)
    c.user.must_change_password = False
    db.execute(delete(UserSession).where(UserSession.user_id == c.user.id,
                                         UserSession.token_hash != token_hash_of(c)))
    audit(db, c.user.username, "password_changed")
    db.commit()
    return {"ok": True}


def token_hash_of(c: Ctx) -> str:
    return c.session.token_hash


__all__ = ["r", "token_hash"]
