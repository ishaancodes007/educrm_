"""The queue: whose turn it is, and why."""
import hashlib
from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from . import access, attention, audit, channels, clock, words, workflow
from .models import Interaction, Lead, LeadDetail, OptOut, StopFlag, User

ROWS = 25
_AFTER_CALL = {"No answer": "No answer", "Call back later": "Asked for a call back",
               "Counselled": "Counselled", "Will apply": "Said they will apply"}


def _reason(row) -> str:
    """The fact that explains the next action."""
    if row.opted_out:
        return "Opted out, do not contact"
    if row.flagged:
        return "May be asking us to stop"
    if row.held:
        return "Under 18, needs guardian consent"
    if row.channel is None:
        return "First call"
    label, day = channels.ADAPTERS[row.channel].label, words.near_day(words.to_ist(row.created_at).date())
    if row.direction == "in":
        verb = {"call": "Called us", "video": "Joined a video call", "walkin": "Visited",
                "webform": "Sent an enquiry", "email": "Sent an email"}.get(row.channel, f"Wrote on {label}")
        return f"{verb} {day}"
    if row.channel in ("call", "video"):
        return f"{_AFTER_CALL.get(row.status, 'Call has no outcome yet')}, {day}"
    return f"No reply since {day}"


def fetch(db: Session, user: User, before) -> dict:
    """Open students due before a date, most urgent first. A counsellor also gets those
    who need attention; a team lead sees them as findings instead."""
    urgent = attention.find(db, user) if user.role == "counsellor" else []
    last = (select(Interaction.lead_id, func.max(Interaction.id).label("id"))
            .where(Interaction.kind != "automatic").group_by(Interaction.lead_id).subquery())
    due = (access.visible_leads(user).join(LeadDetail, LeadDetail.lead_id == Lead.id)
           .where(Lead.stage.in_(workflow.OPEN), LeadDetail.next_on < before))
    today = clock.today()
    total, late = db.execute(due.with_only_columns(
        func.count(), func.coalesce(func.sum(case((LeadDetail.next_on < today, 1), else_=0)), 0))
    ).one()
    rows = db.execute(
        due.join(User, User.id == Lead.owner_id)
        .outerjoin(last, last.c.lead_id == Lead.id)
        .outerjoin(Interaction, Interaction.id == last.c.id)
        .outerjoin(OptOut, OptOut.lead_id == Lead.id)
        .outerjoin(StopFlag, StopFlag.lead_id == Lead.id)
        .with_only_columns(
            Lead.id, Lead.full_name, Lead.course, Lead.stage, Lead.owner_id,
            User.full_name.label("owner"), LeadDetail.next_on, Interaction.channel,
            Interaction.direction, Interaction.status, Interaction.created_at,
            OptOut.lead_id.label("opted_out"), StopFlag.lead_id.label("flagged"),
            workflow.held_sql().label("held"))
        # On the same day, a student who is waiting for an answer comes first.
        .order_by(LeadDetail.next_on, case((Interaction.direction == "in", 0), else_=1),
                  Interaction.created_at.desc(), Lead.id).limit(ROWS)).all()
    shown = []
    for row in rows:
        waiting = row.direction == "in" and words.to_ist(row.created_at).date() == today
        shown.append({
            "id": row.id, "name": row.full_name, "course": row.course, "stage": row.stage,
            "owner_id": row.owner_id, "owner": row.owner, "late": row.next_on < today,
            "margin": words.late_by(row.next_on) if row.next_on < today
            else words.at(row.created_at) if waiting else "Today",
            "reason": _reason(row), "can_call": not (row.opted_out or row.held),
            "fresh": waiting and clock.now() - row.created_at < timedelta(seconds=15)})
    facts = [(r["id"], r["margin"], r["reason"]) for r in shown]
    facts += [(s["id"], s["margin"], s["short"], s["more"]) for s in urgent[:attention.SHOWN]]
    return {"total": total, "late": late, "rows": shown, "urgent": urgent[:attention.SHOWN],
            "urgent_total": len(urgent),
            "seen": hashlib.sha256(repr((total, facts)).encode()).hexdigest()[:12]}


def queue(db: Session, settings, user: User, before, seen: str | None = None) -> dict | None:
    """The queue, counted towards the list limit like a page of the student list.
    None if it is still what the screen shows (`seen`)."""
    found = fetch(db, user, before)
    if seen == found["seen"]:
        return None
    pages = access.list_pages_last_hour(db, user)
    names = found["rows"] + found["urgent"]
    if names and "page=home" not in pages and len(pages) >= settings.list_pages_per_hour:
        audit.append(db, settings.audit_key, "list.refused", actor_id=user.id,
                     detail="page=home rate_limit")
        return found | {"rows": None, "urgent": []}
    audit.append(db, settings.audit_key, "list.view", actor_id=user.id,
                 detail=f"page=home ids={','.join(str(i) for i in dict.fromkeys(r['id'] for r in names))}")
    return found
