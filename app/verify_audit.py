"""Check the audit chain: python -m app.verify_audit [--expect-head HASH]

The chain alone cannot show that the newest rows were cut off. Note the head
hash somewhere outside the database and pass it back with --expect-head.
"""
import argparse
import sys

from sqlalchemy import select

from . import audit
from .config import load_settings
from .db import make_engine, make_session_factory
from .models import AuditEvent


def main(argv=None, settings=None) -> int:
    parser = argparse.ArgumentParser(description="Verify the audit log hash chain.")
    parser.add_argument("--expect-head", help="a head hash noted earlier; it must still be in the log")
    args = parser.parse_args(argv)
    settings = settings or load_settings()

    with make_session_factory(make_engine(settings.database_url))() as db:
        ok, _count, head, message = audit.verify(db, settings.audit_key)
        if ok and args.expect_head:
            if not db.scalar(select(AuditEvent.id).where(AuditEvent.hash == args.expect_head)):
                ok, message = False, "The expected head hash is gone: newer events were removed."
    print(("OK: " if ok else "FAILED: ") + message)
    if ok:
        print(f"Head hash: {head}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
