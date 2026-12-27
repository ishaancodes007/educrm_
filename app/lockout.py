"""Too many wrong passwords: refuse the username, or the computer, for a while.

Command line, for when even the manager is locked out:
    python -m app.lockout manager                 lift the lock
    python -m app.lockout manager --new-password  and print a one-time password

Works the same for usernames that do not exist, so it tells nobody which ones do.
Only a keyed hash of what was typed is kept.
"""
import argparse
import hashlib
import hmac
import sys
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import audit, clock
from .models import LoginGuard, User


def _name_key(settings, username: str) -> str:
    typed = f"login:{username.strip().lower()}".encode()
    return hmac.new(settings.hash_key.encode(), typed, hashlib.sha256).hexdigest()


def _keys(settings, username: str, device_id) -> list[tuple[str, int, str]]:
    """(key, wrong passwords allowed, what the audit log calls it). A computer may
    be shared by several people, so it is allowed more."""
    return [(_name_key(settings, username), settings.login_tries, "username"),
            (f"device:{device_id}", settings.login_tries_device, f"device={device_id}")]


def locked_until(db: Session, settings, username: str, device_id) -> datetime | None:
    ends = [row.locked_until for key, *_rest in _keys(settings, username, device_id)
            if (row := db.get(LoginGuard, key)) and row.locked_until]
    latest = max(ends, default=None)
    return latest if latest and latest > clock.now() else None


def failed(db: Session, settings, username: str, device_id, user: User | None) -> None:
    """Count one wrong password, and lock at the limit."""
    now, wait = clock.now(), timedelta(minutes=settings.login_lock_minutes)
    db.execute(delete(LoginGuard).where(LoginGuard.last_at < now - max(wait, timedelta(days=1))))
    for key, allowed, label in _keys(settings, username, device_id):
        row = db.get(LoginGuard, key)
        if row is None:
            row = LoginGuard(key=key, failures=0, last_at=now)
            db.add(row)
        if now - row.last_at > wait:
            row.failures = 0
        row.failures, row.last_at = row.failures + 1, now
        if row.failures >= allowed:
            row.failures, row.locked_until = 0, now + wait
            audit.append(db, settings.audit_key, "login.locked",
                         actor_id=user.id if user else None, detail=label)
    db.flush()


def clear_name(db: Session, settings, username: str) -> None:
    db.execute(delete(LoginGuard).where(LoginGuard.key == _name_key(settings, username)))


def clear_device(db: Session, device_id) -> None:
    db.execute(delete(LoginGuard).where(LoginGuard.key == f"device:{device_id}"))


def locks(db: Session, settings, people=(), devices=()) -> tuple[dict, dict]:
    """({user ID: locked until}, {device ID: locked until}) for those locked now."""
    ends = dict(db.execute(select(LoginGuard.key, LoginGuard.locked_until)
                           .where(LoginGuard.locked_until > clock.now())).all())
    names = {p.id: ends[k] for p in people if (k := _name_key(settings, p.username)) in ends}
    return names, {d.id: ends[k] for d in devices if (k := f"device:{d.id}") in ends}


def main(argv=None, settings=None) -> int:
    from . import staff  # here, so that signing in does not depend on the staff page
    from .config import load_settings
    from .devices import open_database

    parser = argparse.ArgumentParser(description="Let someone who is locked out sign in again.")
    parser.add_argument("username")
    parser.add_argument("--new-password", action="store_true", help="also make a one-time password")
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    with open_database(settings)() as db:
        user = db.scalar(select(User).where(User.username == args.username.strip().lower()))
        if user is None:
            print("No such username.")
            return 1
        clear_name(db, settings, user.username)
        db.execute(delete(LoginGuard).where(LoginGuard.key.startswith("device:")))
        audit.append(db, settings.audit_key, "login.lock_lifted", detail=f"user={user.id} command_line")
        if args.new_password:
            staff.state_of(db, user).active = True
            print(f"One-time password: {staff.reset_password(db, settings, user, None)}")
        db.commit()
    print(f"{user.username} can sign in again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
