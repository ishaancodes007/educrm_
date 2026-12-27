"""Slow copying: people who open many students but do not work on them.

Two plain rules over the past 24 hours, so the reason can be shown and argued
with. It points the manager at something to ask about. It blocks nobody.
"""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .models import AuditEvent, User

OPENED = 12        # fewer than this is ordinary looking around
WORKED_SHARE = 0.25


def unusual(db: Session) -> list[dict]:
    since = audit.timestamp(clock.now() - timedelta(hours=24))
    opened, worked, stopped = {}, {}, {}
    for actor, action, lead, detail in db.execute(
            select(AuditEvent.actor_id, AuditEvent.action, AuditEvent.lead_id, AuditEvent.detail)
            .where(AuditEvent.ts > since, AuditEvent.actor_id.is_not(None))):
        if action.endswith(".refused"):
            if "rate_limit" in detail:
                stopped[actor] = stopped.get(actor, 0) + 1
        elif lead is not None:
            (opened if action == "lead.view" else worked).setdefault(actor, set()).add(lead)
    found = []
    for person in db.scalars(select(User).where(User.id.in_(set(opened) | set(stopped)))
                             .order_by(User.id)):
        seen = opened.get(person.id, set())
        done = len(seen & worked.get(person.id, set()))
        why = []
        if len(seen) >= OPENED and done < WORKED_SHARE * len(seen):
            why.append(f"Opened {len(seen)} students and worked on {done or 'none'} of them.")
        if stopped.get(person.id):
            times = stopped[person.id]
            why.append(f"Hit the hourly limit {'once' if times == 1 else f'{times} times'}.")
        if why:
            found.append({"id": person.id, "who": person.full_name, "why": " ".join(why)})
    return found
