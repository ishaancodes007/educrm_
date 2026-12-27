"""Settings, read from the environment and .env."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
COURSES = ["B.Tech Computer Science", "B.Com", "BBA", "BA Psychology", "B.Des", "MBA", "MCA"]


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
    list_pages_per_hour: int = 8
    login_tries: int = 5  # wrong passwords before a username is refused
    login_tries_device: int = 15  # and before a computer is
    login_lock_minutes: int = 15
    proxy_secret: str = ""  # empty means every request is refused
    allowed_ips: str = "127.0.0.1,::1"
    https_port: int = 8443
    public_port: int = 8444
    public_posts_per_hour: int = 10  # per client address
    public_posts_per_hour_total: int = 300
    simulator: bool = True
    office_name: str = "Admissions office"
    courses: tuple = tuple(COURSES)
    # Real email. Without an address and a password, email stays simulated.
    email_address: str = ""
    email_password: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    email_allowlist: tuple = ()  # who may get real email; ("*",) is everyone
    email_test_student: int = 0  # the seed gives this one the first allowed address
    # AI drafts. Without a model, the buttons are not shown. Only this computer is allowed.
    ai_model: str = ""
    ai_url: str = "http://127.0.0.1:11434"
    ai_seconds: int = 120

    @property
    def email_on(self) -> bool:
        return bool(self.email_address and self.email_password)


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    missing = [k for k in ("ENCRYPTION_KEY", "HASH_KEY", "AUDIT_KEY", "PROXY_SECRET") if not os.getenv(k)]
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
        list_pages_per_hour=int(os.getenv("LIST_PAGES_PER_HOUR", "8")),
        login_tries=int(os.getenv("LOGIN_TRIES", "5")),
        login_tries_device=int(os.getenv("LOGIN_TRIES_DEVICE", "15")),
        login_lock_minutes=int(os.getenv("LOGIN_LOCK_MINUTES", "15")),
        proxy_secret=os.environ["PROXY_SECRET"],
        allowed_ips=os.getenv("ALLOWED_IPS", "127.0.0.1,::1"),
        https_port=int(os.getenv("HTTPS_PORT", "8443")),
        public_port=int(os.getenv("PUBLIC_PORT", "8444")),
        public_posts_per_hour=int(os.getenv("PUBLIC_POSTS_PER_HOUR", "10")),
        public_posts_per_hour_total=int(os.getenv("PUBLIC_POSTS_PER_HOUR_TOTAL", "300")),
        simulator=os.getenv("SIMULATOR", "true").lower() == "true",
        office_name=os.getenv("OFFICE_NAME", "Admissions office"),
        courses=tuple(c.strip()[:80] for c in os.getenv("COURSES", "").split(";") if c.strip())
        or tuple(COURSES),
        email_address=os.getenv("EMAIL_ADDRESS", "").strip().lower(),
        email_password=os.getenv("EMAIL_PASSWORD", ""),
        smtp_host=os.getenv("SMTP_HOST") or "smtp.gmail.com",
        smtp_port=int(os.getenv("SMTP_PORT") or 465),
        imap_host=os.getenv("IMAP_HOST") or "imap.gmail.com",
        imap_port=int(os.getenv("IMAP_PORT") or 993),
        email_allowlist=tuple(a.strip().lower() for a in os.getenv("EMAIL_ALLOWLIST", "").split(",")
                              if a.strip()),
        ai_model=os.getenv("AI_MODEL", "").strip(),
        ai_url=os.getenv("AI_URL") or "http://127.0.0.1:11434",
        ai_seconds=int(os.getenv("AI_SECONDS") or 120),
        email_test_student=int(os.getenv("EMAIL_TEST_STUDENT") or 0),
    )
