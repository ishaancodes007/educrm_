"""Page codes: which person, computer and moment a photographed screen came from.

Opening a student or a list writes an audit event. The page shows that event's
number as a short code with a keyed check, so a code cannot be made up.
"""
import hashlib
import hmac
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, words
from .models import AuditEvent, Device, User

LETTERS = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # nothing that looks like something else
CHECK = 4


def _write(number: int, length: int) -> str:
    text = ""
    while number or len(text) < length:
        number, digit = divmod(number, len(LETTERS))
        text = LETTERS[digit] + text
    return text


def code(key: str, event_id: int) -> str:
    digest = hmac.new(key.encode(), f"page:{event_id}".encode(), hashlib.sha256).digest()
    check = int.from_bytes(digest[:8], "big") % len(LETTERS) ** CHECK
    return f"{_write(event_id, 3)}-{_write(check, CHECK)}"


def find(db: Session, key: str, typed: str) -> AuditEvent | None:
    """The page view behind a code, or None if we never issued that code."""
    text = "".join(c for c in typed.upper() if c in LETTERS)
    number = 0
    for letter in text[:-CHECK]:
        number = number * len(LETTERS) + LETTERS.index(letter)
    if not 0 < number < 2**62 or not hmac.compare_digest(
            code(key, number).replace("-", ""), text):
        return None
    event = db.get(AuditEvent, number)
    return event if event and event.action in ("lead.view", "list.view") else None


def describe(db: Session, event: AuditEvent) -> dict:
    """Who saw what, where and when, and what else they opened around then."""
    facts = dict(part.split("=", 1) for part in event.detail.split() if "=" in part)
    device = db.get(Device, int(facts["device"])) if facts.get("device", "").isdigit() else None
    person = db.get(User, event.actor_id)
    moment = datetime.fromisoformat(event.ts)
    nearby = set(db.scalars(select(AuditEvent.lead_id).where(
        AuditEvent.actor_id == event.actor_id, AuditEvent.action == "lead.view",
        AuditEvent.ts.between(audit.timestamp(moment - timedelta(minutes=30)),
                              audit.timestamp(moment + timedelta(minutes=30))))))
    listed = len([i for i in facts.get("ids", "").split(",") if i])
    return {"who": person.full_name, "username": person.username, "when": words.when(moment),
            "device": device.name if device else "not recorded", "lead": event.lead_id,
            "listed": listed, "nearby": len(nearby), "reference": event.id}
