"""Who may see which lead, and how many. All lead queries go through here."""
from datetime import timedelta

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from . import audit, clock
from .models import AuditEvent, Lead, User


def visible_leads(user: User):
    """A SELECT limited to the leads this user is allowed to see."""
    query = select(Lead)
    if user.role == "manager":
        return query
    if user.role == "team_lead" and user.team_id is not None:
        return query.where(Lead.team_id == user.team_id)
    if user.role == "counsellor":
        return query.where(Lead.owner_id == user.id)
    return query.where(false())


def viewed_last_hour(db: Session, user: User) -> set[int]:
    """Different lead records this user opened in the past 60 minutes."""
    cutoff = audit.timestamp(clock.now() - timedelta(hours=1))
    return set(db.scalars(
        select(AuditEvent.lead_id).distinct().where(
            AuditEvent.actor_id == user.id,
            AuditEvent.action == "lead.view",
            AuditEvent.ts > cutoff,
        )
    ))
