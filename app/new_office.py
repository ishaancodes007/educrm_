"""Start with your own people instead of the demo ones:
python -m app.new_office

Creates an empty CRM with one manager, who then adds everyone else on the Staff
page. An existing database is copied to a backup file first. Office computers
stay registered.
"""
import argparse
import getpass
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import func, select

from . import clock, devices, staff
from .config import load_settings
from .db import make_engine, make_session_factory
from .models import Base, Device, User
from .workflow import Refused


def start(settings, full_name, username, password) -> tuple[Path | None, int]:
    """Return (backup file, office computers kept)."""
    if len(password) < staff.MIN_PASSWORD:
        raise Refused("short", f"Use at least {staff.MIN_PASSWORD} characters for the password.")
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        used = db.scalar(select(func.count(User.id)))
        kept = [(d.fingerprint, d.name, d.status) for d in db.scalars(select(Device).order_by(Device.id))]
    backup = None
    if used:
        source = Path(settings.database_url.removeprefix("sqlite:///"))
        backup = source.with_name(f"{source.stem}-before-{clock.now():%Y%m%d-%H%M%S}.db")
        old, new = sqlite3.connect(source), sqlite3.connect(backup)
        old.backup(new)
        old.close()
        new.close()
    # One transaction: if the name or password is refused, nothing is lost.
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        Base.metadata.create_all(connection)
        with make_session_factory(engine)(bind=connection) as db:
            staff.create(db, settings, full_name, username, "manager", password=password)
            for fingerprint, name, status in kept:
                device = devices.register(db, settings.audit_key, fingerprint, name,
                                          username.strip().lower())
                if status != "active":
                    devices.set_status(db, settings.audit_key, device, status)
            db.commit()
    engine.dispose()
    return backup, len(kept)


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter
                            ).parse_args()
    settings = load_settings()
    print("This starts an empty CRM: no demo students, no demo staff.")
    print("A database already here is copied to a backup file first. Stop the app before you go on.\n")
    if input("Type YES to go on: ").strip() != "YES":
        print("Nothing was changed.")
        return 1
    full_name = input("Manager's full name: ")
    username = input("Manager's username (small letters): ")
    password = getpass.getpass("Password, 12 or more characters (nothing shows as you type): ")
    if getpass.getpass("The same password again: ") != password:
        print("The two passwords are different. Nothing was changed.")
        return 1
    try:
        backup, kept = start(settings, full_name, username, password)
    except Refused as refused:
        print(f"{refused.text} Nothing was changed.")
        return 1
    if backup:
        print(f"\nThe old database is in {backup.name}.")
    print(f"Done. {kept} office computer{' is' if kept == 1 else 's are'} registered.")
    if not kept:
        print("Register this one: python -m app.devices register certs/devices/laptop.crt "
              f"--name laptop --owner {username.strip().lower()}")
    print("Start the app, sign in, and add your staff on the Staff page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
