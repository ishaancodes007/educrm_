"""Who may see which lead, and how many. All lead queries go through here."""
from datetime import timedelta

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from . import audit, clock
from .models import AuditEvent, Lead, LeadMerge, ReviewItem, User


def visible_leads(user: User):
    """A SELECT limited to the leads this user is allowed to see."""
    query = select(Lead).where(Lead.id.not_in(select(LeadMerge.lead_id)))
    if user.role == "manager":
        return query
    if user.role == "team_lead" and user.team_id is not None:
        return query.where(Lead.team_id == user.team_id)
    if user.role == "counsellor":
        return query.where(Lead.owner_id == user.id)
    return query.where(false())


def can_review(user: User) -> bool:
    return user.role in ("team_lead", "manager")


def open_reviews(db: Session, user: User) -> list[ReviewItem]:
    """Open review items: a team lead gets new contacts and items about their
    own team's leads; the manager gets all of them."""
    items = db.scalars(select(ReviewItem).where(ReviewItem.status == "open")
                       .order_by(ReviewItem.id)).all()
    if user.role == "manager":
        return list(items)
    if user.role != "team_lead":
        return []
    team = set(db.scalars(visible_leads(user).with_only_columns(Lead.id)))
    return [i for i in items if i.reason == "new_contact" or team & candidate_ids(i)]


def candidate_ids(item: ReviewItem) -> set[int]:
    return {int(n) for n in item.candidates.split(",") if n}


def list_pages_last_hour(db: Session, user: User) -> set[str]:
    """Different list pages ("page=N") this user opened in the past 60 minutes."""
    cutoff = audit.timestamp(clock.now() - timedelta(hours=1))
    details = db.scalars(select(AuditEvent.detail).where(
        AuditEvent.actor_id == user.id,
        AuditEvent.action == "list.view",
        AuditEvent.ts > cutoff,
    ))
    # An empty page shows no records, so it does not count.
    return {d.split(" ")[0] for d in details if not d.endswith("ids=")}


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
