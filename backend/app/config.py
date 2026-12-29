"""Settings. Values come from environment variables or the .env file named by IDSS_ENV_FILE."""
import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IDSS_", env_file=os.environ.get("IDSS_ENV_FILE", str(ROOT / ".env")), extra="ignore"
    )
    database_url: str = "postgresql+psycopg://idss:idss@127.0.0.1:5432/idss"
    db_pool_size: int = 20  # connections per web process; keep processes x this below max_connections
    secret_key: str = ""  # Fernet key; install.ps1 generates one
    data_dir: Path = ROOT / "data"
    frontend_dir: Path = ROOT / "frontend" / "dist"
    cookie_secure: bool = True
    session_idle_minutes: int = 30
    session_max_hours: int = 12
    require_mfa: bool = True  # for privileged roles
    rate_limit_per_minute: int = 900
    login_limit_per_minute: int = 60  # per client address
    max_upload_mb: int = 100
    assistant_enabled: bool = True
    simulator_enabled: bool = False
    basemap_url: str = ""  # optional raster tile template approved by the department
    timezone: str = "Asia/Kolkata"


@lru_cache
def settings() -> Settings:
    return Settings()
