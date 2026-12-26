"""Office device register.

Command line, which works even when no device can reach the app:
    python -m app.devices list
    python -m app.devices revoke 2
    python -m app.devices restore 2
    python -m app.devices register certs/devices/NAME.crt --name NAME --owner manager
"""
import argparse
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from sqlalchemy import select

from . import audit, clock
from .config import load_settings
from .db import make_engine, make_session_factory
from .models import Base, Device, User


def fingerprint_of(certificate) -> str:
    """The same value Caddy reports: SHA-256 of the certificate, in hex."""
    return certificate.fingerprint(hashes.SHA256()).hex()


def register(db, audit_key, fingerprint, name, owner_username) -> Device:
    owner = db.scalar(select(User).where(User.username == owner_username))
    if owner is None:
        raise SystemExit("No such user. Run the seed command first, or check --owner.")
    device = db.scalar(select(Device).where(Device.fingerprint == fingerprint))
    if device:
        raise SystemExit(f"That certificate is already registered as device {device.id}.")
    device = Device(fingerprint=fingerprint, name=name[:60], owner_id=owner.id,
                    status="active", created_at=clock.now())
    db.add(device)
    db.flush()
    audit.append(db, audit_key, "device.registered", detail=f"device={device.id}")
    return device


def set_status(db, audit_key, device, status, actor_id=None) -> None:
    device.status = status
    action = "device.revoked" if status == "revoked" else "device.restored"
    audit.append(db, audit_key, action, actor_id=actor_id, detail=f"device={device.id}")


def open_database(settings):
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    return make_session_factory(engine)


def main(argv=None, settings=None) -> int:
    parser = argparse.ArgumentParser(description="Manage office devices.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    for name in ("revoke", "restore"):
        commands.add_parser(name).add_argument("device_id", type=int)
    add = commands.add_parser("register")
    add.add_argument("certificate", type=Path)
    add.add_argument("--name", required=True)
    add.add_argument("--owner", required=True)
    args = parser.parse_args(argv)
    settings = settings or load_settings()

    with open_database(settings)() as db:
        if args.command == "list":
            for d in db.scalars(select(Device).order_by(Device.id)):
                print(f"{d.id:>3}  {d.status:<8} {d.owner.username:<12} {d.name}  {d.fingerprint[:16]}")
        elif args.command == "register":
            certificate = x509.load_pem_x509_certificate(args.certificate.read_bytes())
            device = register(db, settings.audit_key, fingerprint_of(certificate),
                              args.name, args.owner)
            print(f"Registered device {device.id}.")
        else:
            device = db.get(Device, args.device_id)
            if device is None:
                print("No device with that ID.")
                return 1
            status = "revoked" if args.command == "revoke" else "active"
            set_status(db, settings.audit_key, device, status)
            print(f"Device {device.id} is now {status}.")
        db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
