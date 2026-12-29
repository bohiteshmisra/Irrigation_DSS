"""API tests run against a real PostgreSQL/PostGIS database named in IDSS_TEST_DATABASE_URL. It is wiped."""
import os

from cryptography.fernet import Fernet

URL = os.environ.get("IDSS_TEST_DATABASE_URL", "postgresql+psycopg://idss:idss@127.0.0.1:5432/idss_test")
assert URL.rsplit("/", 1)[1].split("?")[0].endswith("_test"), "The test database name must end in _test"
os.environ.update(IDSS_DATABASE_URL=URL, IDSS_SECRET_KEY=Fernet.generate_key().decode(), IDSS_COOKIE_SECURE="false",
                  IDSS_REQUIRE_MFA="true", IDSS_ENV_FILE="none", IDSS_RATE_LIMIT_PER_MINUTE="100000", IDSS_LOGIN_LIMIT_PER_MINUTE="100000")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

PW = "Demo-pass-2026x"


@pytest.fixture(scope="session")
def database(tmp_path_factory):
    os.environ["IDSS_DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    from app.config import settings
    settings.cache_clear()
    import sys

    from app import manage
    from app.connectors import run_simulator
    from app.db import SessionLocal, engine
    from app.demo import load
    from app.models import User
    from app.seed import seed
    with engine.begin() as c:
        c.execute(text("drop schema public cascade"))
        c.execute(text("create schema public"))
    sys.argv = ["manage", "migrate"]
    manage.main()
    with SessionLocal() as db:
        seed(db)
        load(db, PW)
        run_simulator(db, days=3)
        from app.security import hasher
        root = db.scalar(select(User.unit_id).where(User.username == "demo.sec"))
        db.add(User(username="root", full_name="Admin", role="admin", unit_id=root, password_hash=hasher.hash(PW), must_change_password=False))
        db.commit()
    return SessionLocal


@pytest.fixture
def db(database):
    with database() as s:
        yield s


@pytest.fixture(scope="session")
def login(database):
    """Signed-in client for a user, with MFA completed where the role needs it."""
    import pyotp

    from app.main import app
    cache = {}

    def do(username):
        if username not in cache:
            c = TestClient(app, headers={"X-IDSS": "1"})
            assert c.post("/api/auth/login", json={"username": username, "password": PW}).status_code == 200
            if c.get("/api/auth/me").json()["pending"] == "mfa_setup":
                secret = c.post("/api/auth/mfa/setup").json()["secret"]
                assert c.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}).status_code == 200
            assert c.get("/api/auth/me").json()["pending"] is None
            cache[username] = c
        return cache[username]
    return do
