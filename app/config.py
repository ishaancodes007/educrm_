"""Settings, read from the environment and .env."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    database_url: str
    encryption_key: str
    hash_key: str
    audit_key: str
    demo_password: str = ""
    view_limit_per_hour: int = 30
    session_idle_minutes: int = 15
    session_max_hours: int = 8
    cookie_secure: bool = False


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    missing = [k for k in ("ENCRYPTION_KEY", "HASH_KEY", "AUDIT_KEY") if not os.getenv(k)]
    if missing:
        raise SystemExit(f"Missing {', '.join(missing)}. Run: python -m app.setup_env")
    return Settings(
        database_url=os.getenv("DATABASE_URL") or f"sqlite:///{(ROOT / 'educrm.db').as_posix()}",
        encryption_key=os.environ["ENCRYPTION_KEY"],
        hash_key=os.environ["HASH_KEY"],
        audit_key=os.environ["AUDIT_KEY"],
        demo_password=os.getenv("DEMO_PASSWORD", ""),
        view_limit_per_hour=int(os.getenv("VIEW_LIMIT_PER_HOUR", "30")),
        session_idle_minutes=int(os.getenv("SESSION_IDLE_MINUTES", "15")),
        session_max_hours=int(os.getenv("SESSION_MAX_HOURS", "8")),
        cookie_secure=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    )
