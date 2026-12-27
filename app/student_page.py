"""Everything the student page shows, already masked and in plain words."""
import hashlib

from sqlalchemy import select

from . import attention, channels, clock, mail, optout, promise, words, workflow
from .models import Interaction, MailItem
from .protect import mask_email, mask_phone

SENDABLE = ("whatsapp", "call", "sms", "email", "video")
DONE = {
    "whatsapp": "Sent on WhatsApp.", "sms": "SMS sent.", "email": "Email sent.",
    "queued": "Sending the email. The timeline shows when it has gone.",
    "video": "Video call placed.", "call": "Call placed.", "walkin": "Visit saved.",
    "outcome": "Call saved.", "stage": "Plan saved.", "age": "Age saved.",
    "consent": "Permission saved.", "reassign": "Student reassigned.",
    "promise": "Promise saved.", "decided": "Decision saved. The counsellor is told.",
}


def timeline(db, lead, first, after=None):
    """[(day heading, [items])], newest first. Items after ID `after` are new on screen."""
    days, items = [], channels.timeline(db, lead)
    mails = {m.interaction_id: m for m in db.scalars(
        select(MailItem).where(MailItem.interaction_id.in_([i.id for i in items])))}
    for item in items:
        real = mails.get(item.id)
        heading = words.long_day(words.to_ist(item.created_at).date())
        if not days or days[-1][0] != heading:
            days.append((heading, []))
        actor = item.actor.full_name if item.actor else ""
        days[-1][1].append({
            "id": item.id, "time": words.at(item.created_at), "channel": item.channel,
            "label": channels.ADAPTERS[item.channel].label, "direction": item.direction,
            "who": f"noted by {actor}" if item.kind == "visit" and actor
            else f"from {first}" if item.direction == "in" else "sent automatically" if item.kind == "automatic" else f"by {actor}",
            "template": item.kind == "template", "body": item.body, "simulated": item.simulated,
            "unverified": item.channel in channels.WEB or (
                item.channel == "email" and item.direction == "in" and not item.simulated
                and not (real and real.verified)),
            "failed": mail.REASONS.get(real.reason, "") if real and real.state == "failed" else "",
            "status": "" if item.status in ("received", "recorded", "delivered") else item.status,
            "fresh": after is not None and item.id > after})
    return days


def version(db, lead_id):
    """Changes when the timeline does: a new item, or an email that has now gone."""
    rows = db.execute(select(Interaction.id, Interaction.status)
                      .where(Interaction.lead_id == lead_id).order_by(Interaction.id)).all()
    return hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()[:12]


def build(db, settings, protector, lead, user):
    phone, email = protector.decrypt(lead.phone_enc), protector.decrypt(lead.email_enc)
    row, today = workflow.details(db, lead.id), clock.today()
    first, age = words.first_name(lead.full_name), workflow.age_now(row)
    blocked = {}
    for name in SENDABLE:
        adapter = channels.adapter_for(settings, name)
        refused = channels.why_not(db, lead, adapter, phone if adapter.address == "phone" else email)
        blocked[name] = refused.text if refused else ""

    call = workflow.open_call(db, lead)
    outcomes = []
    if call:
        for number, (key, (label, _target, _days)) in enumerate(workflow.OUTCOMES.items(), 1):
            stage, due = workflow.effect(lead.stage, key)
            outcomes.append((number, key, label, stage, words.day(due) if due else ""))
    if row.next_on is None:
        plan, late = "Nothing planned. This student is closed.", False
    else:
        late = row.next_on < today
        away = (row.next_on - today).days
        plan = (f"Was due {words.day(row.next_on)}, {words.late_by(row.next_on)}" if late
                else "Due today" if away == 0
                else f"Due {words.day(row.next_on)}, {'tomorrow' if away == 1 else f'in {away} days'}")

    history = workflow.consent_history(db, lead.id)
    contact = next((r for r in history if r.kind == "contact"), None)
    guardian = next((r for r in history if r.kind == "guardian"), None)

    def state(record):
        if record is None:
            return "Not recorded"
        return (f"{'Yes' if record.given else 'Withdrawn'}, {words.day(words.to_ist(record.created_at))}. "
                f"{workflow.way(record)}.")

    window = channels.whatsapp_window_ends(db, lead)
    items = channels.timeline(db, lead)
    flagged = channels.flag_of(db, lead.id)
    asked = next((i for i in items if i.direction == "in"), None)  # their latest message
    day = promise.read(asked.body, words.to_ist(asked.created_at).date()) if asked else None
    if day and (day < today or day == row.next_on or row.next_on is None):
        day = None
    urgent = attention.find(db, user, lead.id)
    return {
        "why": urgent[0]["why"][:2] if urgent else [],
        "id": lead.id, "name": lead.full_name, "first": first, "course": lead.course,
        "city": lead.city, "stage": lead.stage, "owner": lead.owner.full_name,
        "owner_id": lead.owner_id, "created": words.day(words.to_ist(lead.created_at).date()),
        "phone": mask_phone(phone) if phone else "not given",
        "email": mask_email(email) if email else "not given",
        "track": workflow.STAGES[:-1], "at": workflow.STAGES.index(lead.stage),
        "dropped": lead.stage == "Dropped",
        "drop_reason": next((i.status for i in items if i.status == "Not interested"), ""),
        "age": age, "minor": age is not None and age < workflow.ADULT,
        "held": workflow.held_for_guardian(db, lead.id),
        "opt_out": channels.opt_out_of(db, lead.id), "flag": flagged,
        "flagged_text": next((i.body for i in items if i.direction == "in"
                              and optout.read(i.body) == "unsure"), "") if flagged else "",
        "asked_day": day, "asked_label": f"{day:%A}, {words.day(day)}" if day else "",
        "asked_text": asked.body[:120] if day else "",
        "plan": plan, "late": late, "blocked": blocked, "outcomes": outcomes,
        "call_time": words.at(call.created_at) if call else "",
        "call_label": "Call" if not call or call.direction == "out" else "Incoming call",
        "contact_state": state(contact), "guardian_state": state(guardian), "history": history,
        "window": window, "closing": bool(window) and (window - clock.now()).total_seconds() < 3600,
        "real_email": settings.email_on, "version": version(db, lead.id),
        "last_id": max((i.id for i in items), default=0),
        "best": "whatsapp" if window else "call",
    }
