from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import settings

engine = create_engine(settings().database_url, pool_size=settings().db_pool_size, max_overflow=0, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db


__all__ = ["engine", "SessionLocal", "Session", "get_db"]
