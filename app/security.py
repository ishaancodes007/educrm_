"""Passwords and server-side sessions."""
import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy.orm import Session

from . import audit, clock
from .config import Settings
from .models import StaffState, User, UserSession

COOKIE = "educrm_session"
_hasher = PasswordHasher()
# Checked when the username does not exist, so both cases take the same time.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def check_password(user: User | None, password: str) -> bool:
    try:
        _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        return False
    return user is not None


def switched_off(db: Session, user_id: int) -> bool:
    row = db.get(StaffState, user_id)
    return row is not None and not row.active


def must_change_password(db: Session, user_id: int) -> bool:
    row = db.get(StaffState, user_id)
    return row is not None and row.must_change


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    now = clock.now()
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id,
                       created_at=now, last_seen_at=now))
    return token


def end_session(db: Session, token: str | None) -> int | None:
    """Delete the session and return its user ID, if it existed."""
    row = db.get(UserSession, _token_hash(token)) if token else None
    if row is None:
        return None
    db.delete(row)
    return row.user_id


def session_user(db: Session, settings: Settings, token: str | None,
                 active: bool = True) -> User | None:
    """The logged-in user, or None. Expired sessions are removed. A screen
    refreshing itself passes active=False, so it cannot keep a session alive."""
    row = db.get(UserSession, _token_hash(token)) if token else None
    if row is None:
        return None
    now = clock.now()
    idle = now - row.last_seen_at > timedelta(minutes=settings.session_idle_minutes)
    too_old = now - row.created_at > timedelta(hours=settings.session_max_hours)
    if idle or too_old or switched_off(db, row.user_id):
        audit.append(db, settings.audit_key, "session.expired", actor_id=row.user_id)
        db.delete(row)
        return None
    if active:
        row.last_seen_at = now
    return db.get(User, row.user_id)
