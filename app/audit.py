"""Append-only, hash-chained audit log.

Each row's hash is an HMAC over its own fields plus the previous row's hash, so
editing, removing or reordering a row breaks the chain. Rows hold record IDs
and fixed codes only, never names, phone numbers, emails or typed input.
"""
import hashlib
import hmac
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import clock
from .models import AuditEvent

GENESIS = "0" * 64


def _digest(key: str, event: AuditEvent) -> str:
    fields = [event.id, event.ts, event.actor_id, event.action,
              event.lead_id, event.detail, event.prev_hash]
    payload = json.dumps(fields, separators=(",", ":")).encode()
    return hmac.new(key.encode(), payload, hashlib.sha256).hexdigest()


def timestamp(moment) -> str:
    return moment.isoformat(timespec="microseconds")


def append(db: Session, key: str, action: str, actor_id: int | None = None,
           lead_id: int | None = None, detail: str = "") -> AuditEvent:
    """Add one event. The caller commits."""
    last = db.scalar(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1))
    event = AuditEvent(
        id=last.id + 1 if last else 1,
        ts=timestamp(clock.now()),
        actor_id=actor_id,
        action=action,
        lead_id=lead_id,
        detail=detail,
        prev_hash=last.hash if last else GENESIS,
    )
    event.hash = _digest(key, event)
    db.add(event)
    db.flush()
    return event


def verify(db: Session, key: str) -> tuple[bool, int, str, str]:
    """Return (ok, events checked, head hash, message)."""
    prev, count = GENESIS, 0
    for event in db.scalars(select(AuditEvent).order_by(AuditEvent.id)).yield_per(500):
        expected_id = count + 1
        if event.id != expected_id:
            return False, count, prev, f"Event {expected_id} is missing."
        if event.prev_hash != prev:
            return False, count, prev, f"Event {event.id} does not link to the one before it."
        if not hmac.compare_digest(event.hash, _digest(key, event)):
            return False, count, prev, f"Event {event.id} has been altered."
        prev, count = event.hash, expected_id
    return True, count, prev, f"Chain intact: {count} events."
