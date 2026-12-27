"""Automatic messages: four fixed rules that the manager can switch on.

Each goes through the same send() as a counsellor's message. A unique key for the
rule, student and occasion is stored in the same transaction as the message, so
nothing is sent twice, even after a crash or a restart.
"""
import logging
import threading
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import attention, audit, channels, clock, notify, words, workflow
from .models import (AgreedPlan, AutoSent, ConsentRecord, Interaction, Lead, LeadDetail, LeadMerge,
                     StageSince, SystemState, User)

log = logging.getLogger("educrm.automatic")
STOP_LINE = " Reply STOP to hear no more from us."
AT_ONCE = timedelta(minutes=15)  # a new enquiry may be thanked at any hour, this soon after it
PER_DAY, PER_WEEK = 1, 3
UNPAID_DAYS = 3

# name: title, when it goes, the words
RULES = {
    "enquiry": ("Enquiry received", "Within a minute of a new student's first message",
                "Thank you for your enquiry{course}. {counsellor} is your admission counsellor and "
                "will contact you."),
    "missed_call": ("Call not answered", "After a call is saved as No answer",
                    "We called you today and could not reach you. What is a good time to talk?"),
    "tomorrow": ("Call or visit tomorrow", "At 10 am the day before, if a day was agreed",
                 "A reminder that we have planned to speak with you tomorrow, {day}. Tell us if "
                 "another day is better."),
    "unpaid": ("Applied, not paid", f"{UNPAID_DAYS} days after applying",
               "We have your application. The admission fee is still open. Reply if you have a "
               "question about it."),
}


# ---- switches: 0 is off, otherwise the time it was switched on ----

def on_since(db: Session, name: str) -> datetime | None:
    row = db.get(SystemState, f"auto_{name}")
    return datetime(1970, 1, 1) + timedelta(seconds=row.value) if row and row.value else None


def switch(db: Session, settings, name: str, on: bool, actor_id: int | None = None) -> None:
    """Only what happens from now on counts, so switching on never writes to old students."""
    row = db.get(SystemState, f"auto_{name}") or SystemState(name=f"auto_{name}", value=0)
    if bool(row.value) == on:
        return
    row.value = int((clock.now() - datetime(1970, 1, 1)).total_seconds()) if on else 0
    db.add(row)
    audit.append(db, settings.audit_key, "automatic.on" if on else "automatic.off",
                 actor_id=actor_id, detail=name)


# ---- what is due ----

def _open():
    return and_(Lead.stage.in_(workflow.OPEN), Lead.id.not_in(select(LeadMerge.lead_id)))


def due(db: Session) -> list[tuple[str, int, datetime, str]]:
    """(rule, lead, when it was triggered, key), for rules that are on."""
    everything = on_since(db, "all")
    if everything is None:
        return []
    now, today, found = clock.now(), clock.today(), []

    def add(rule, lead_id, moment, occasion):
        since = on_since(db, rule)
        if since and moment >= max(since, everything) and moment <= now:
            found.append((rule, lead_id, moment, f"{rule}:{lead_id}:{occasion}"))

    first = (select(Interaction.lead_id, func.min(Interaction.id).label("id"))
             .group_by(Interaction.lead_id).subquery())
    for lead_id, moment in db.execute(
            select(Lead.id, Interaction.created_at).join(first, first.c.lead_id == Lead.id)
            .join(Interaction, Interaction.id == first.c.id)
            .where(_open(), Lead.created_at > now - timedelta(days=1), Interaction.direction == "in",
                   Interaction.channel != "walkin")).all():
        add("enquiry", lead_id, moment, "first")

    last = (select(Interaction.lead_id, func.max(Interaction.id).label("id"))
            .where(Interaction.channel == "call").group_by(Interaction.lead_id).subquery())
    for lead_id, call_id, moment in db.execute(
            select(Lead.id, Interaction.id, Interaction.created_at)
            .join(last, last.c.lead_id == Lead.id).join(Interaction, Interaction.id == last.c.id)
            .where(_open(), Interaction.status == "No answer", Interaction.direction == "out",
                   Interaction.created_at > now - timedelta(hours=9))).all():
        if words.to_ist(moment).date() == today:  # it says "today"
            add("missed_call", lead_id, moment, call_id)

    tomorrow = today + timedelta(days=1)
    ten = datetime.combine(today, datetime.min.time()) + timedelta(hours=attention.OPENS) \
        - timedelta(hours=5, minutes=30)
    for lead_id, agreed in db.execute(
            select(Lead.id, AgreedPlan.at).join(AgreedPlan, AgreedPlan.lead_id == Lead.id)
            .join(LeadDetail, LeadDetail.lead_id == Lead.id)
            .where(_open(), AgreedPlan.on == tomorrow, LeadDetail.next_on == tomorrow)).all():
        add("tomorrow", lead_id, max(agreed, ten), tomorrow)

    for lead_id, applied in db.execute(
            select(Lead.id, StageSince.at).join(StageSince, StageSince.lead_id == Lead.id)
            .where(_open(), Lead.stage == "Applied",
                   StageSince.at > now - timedelta(days=attention.PAY_DAYS))).all():
        add("unpaid", lead_id, applied + timedelta(days=UNPAID_DAYS), applied.date())
    known = set(db.scalars(select(AutoSent.once).where(AutoSent.once.in_([f[3] for f in found]))))
    return [f for f in found if f[3] not in known]


# ---- whether it may go now, and how ----

def not_now(db: Session, lead: Lead, rule: str, triggered: datetime) -> str | None:
    """Why this must wait or not go at all. Opt-out and guardian hold are checked by send()."""
    now = clock.now()
    agreed = db.scalar(select(ConsentRecord.given).where(
        ConsentRecord.lead_id == lead.id, ConsentRecord.kind == "contact")
        .order_by(ConsentRecord.id.desc()).limit(1))
    if not agreed:
        return "no consent on record"
    if channels.flag_of(db, lead.id):
        return "may be asking us to stop"
    at_once = rule == "enquiry" and now - triggered <= AT_ONCE
    if not at_once and not attention.OPENS <= words.to_ist(now).hour < attention.CLOSES:
        return "outside 10 am to 7 pm"
    midnight = datetime.combine(clock.today(), datetime.min.time()) - timedelta(hours=5, minutes=30)
    for start, most in ((midnight, PER_DAY), (now - timedelta(days=7), PER_WEEK)):
        if db.scalar(select(func.count(Interaction.id)).where(
                Interaction.lead_id == lead.id, Interaction.kind == "automatic",
                Interaction.created_at > start)) >= most:
            return "enough automatic messages for now"
    return None


def wrote_since(db: Session, lead_id: int, rule: str, triggered: datetime) -> bool:
    """The student wrote after this became due. A payment reminder also waits for anyone
    whose question is still open."""
    items = db.execute(select(Interaction.direction, Interaction.kind, Interaction.created_at,
                              Interaction.status)
                       .where(Interaction.lead_id == lead_id, Interaction.channel != "walkin",
                              Interaction.status != "automatic reply")
                       .order_by(Interaction.created_at.desc(), Interaction.id.desc()).limit(50)).all()
    if any(i.direction == "in" and i.created_at > triggered for i in items):
        return True
    latest = next((i for i in items if i.kind != "automatic" and i.status != "No answer"), None)
    return rule == "unpaid" and latest is not None and latest.direction == "in"


def channel_for(db: Session, settings, protector, lead: Lead) -> str | None:
    """Real email if it can go, otherwise WhatsApp inside its 24 hours, SMS, then email."""
    order = ["whatsapp", "sms", "email"]
    if settings.email_on:
        order.insert(0, "email")
    for name in order:
        adapter = channels.adapter_for(settings, name)
        address = protector.decrypt(lead.phone_enc if adapter.address == "phone" else lead.email_enc)
        if channels.why_not(db, lead, adapter, address) is None and (
                name != "whatsapp" or channels.whatsapp_window_ends(db, lead)):
            return name
    return None


def wording(settings, rule: str, lead: Lead) -> str:
    # Only a course that we offer is repeated: on the website anyone can type anything.
    return RULES[rule][2].format(
        course=f" about {lead.course}" if lead.course in settings.courses else "",
        counsellor=lead.owner.full_name, day=f"{clock.today() + timedelta(days=1):%A}")


def run(sessions, settings, protector) -> int:
    """Send what is due. One transaction for each message."""
    with sessions() as db:
        waiting = due(db)
        db.commit()
    sent = 0
    for rule, lead_id, triggered, key in waiting:
        with sessions() as db:
            try:
                sent += _one(db, settings, protector, rule, lead_id, triggered, key)
                db.commit()
            except IntegrityError:  # another process was first
                db.rollback()
            except Exception as error:
                db.rollback()
                log.error("Automatic message skipped: %s", type(error).__name__)
    return sent


def _one(db, settings, protector, rule, lead_id, triggered, key) -> bool:
    lead = db.get(Lead, lead_id)
    if on_since(db, "all") is None or on_since(db, rule) is None:  # switched off meanwhile
        return False
    if wrote_since(db, lead.id, rule, triggered):
        db.add(AutoSent(once=key, rule=rule, lead_id=lead.id, result="handed over",
                        created_at=clock.now()))
        db.flush()
        notify.tell(db, lead.owner_id, "held_back", lead.id)
        audit.append(db, settings.audit_key, "automatic.held_back", lead_id=lead.id, detail=rule)
        return False
    if not_now(db, lead, rule, triggered):
        return False
    channel = channel_for(db, settings, protector, lead)
    if channel is None:
        return False
    db.add(AutoSent(once=key, rule=rule, lead_id=lead.id, result="sent", created_at=clock.now()))
    db.flush()  # the unique key comes first
    text = wording(settings, rule, lead)
    if not channels.adapter_for(settings, channel).queued:
        text += STOP_LINE  # real email has this line already
    channels.send(db, settings, protector, None, lead, channel, text, automatic=True)
    return True


# ---- the background worker ----

class Worker:
    def __init__(self, sessions, settings, protector, every=60):
        self.args = (sessions, settings, protector)
        self.every, self.stopping, self.thread = every, threading.Event(), None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.thread.join(timeout=2)

    def once(self) -> None:
        sessions, settings, protector = self.args
        with sessions() as db:
            channels.collect_public(db, settings, protector)  # even if nobody is signed in
        run(*self.args)
        with sessions() as db:
            notify.check(db)
            db.commit()

    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                self.once()
            except Exception as error:
                log.error("Background check: %s", type(error).__name__)
            self.stopping.wait(self.every)


# ---- the manager's page ----

def state(db: Session) -> str:
    """For the overview."""
    if on_since(db, "all") is None:
        return "Off"
    return f"On, {sum(on_since(db, rule) is not None for rule in RULES)} of {len(RULES)}"


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def refuse(request, user, db):
        crm.record(db, "automatic.refused", actor_id=user.id, detail="not_permitted")
        db.commit()
        return crm.message(request, 403, "Only the manager opens this page",
                           "Your manager decides which messages go out by themselves.", user)

    @app.get("/automatic")
    def rules(request: Request, user: User = Depends(crm.current_user),
              db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            return refuse(request, user, db)
        counts = {(rule, result): n for rule, result, n in db.execute(
            select(AutoSent.rule, AutoSent.result, func.count())
            .where(AutoSent.created_at > clock.now() - timedelta(days=7))
            .group_by(AutoSent.rule, AutoSent.result))}
        rows = [{"key": key, "title": title, "when": when, "on": on_since(db, key) is not None,
                 "text": text.format(course=" about [course]", counsellor="[counsellor]",
                                     day="[day]") + STOP_LINE,
                 "sent": counts.get((key, "sent"), 0), "held": counts.get((key, "handed over"), 0)}
                for key, (title, when, text) in RULES.items()]
        on = on_since(db, "all") is not None
        db.commit()
        return crm.page(request, "automatic.html", user=user, rules=rows, on=on,
                        real_email=settings.email_on)

    @app.post("/automatic")
    def change(request: Request, name: str = Form(max_length=20), on: bool = Form(False),
               user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            return refuse(request, user, db)
        if name == "all" or name in RULES:
            switch(db, settings, name, on, user.id)
        db.commit()
        return RedirectResponse("/automatic", status_code=303)
