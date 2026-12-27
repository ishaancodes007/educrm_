"""The channel gateway: every call, message and visit passes through here.

Outbound: send() checks opt-out and the WhatsApp rule, looks up the student's
number on the server, and hands it to the channel's adapter.
Inbound: receive() scrubs the text, works out whose it is, and puts it on that
lead's timeline or in the review queue.
"""
import json
import logging
import re
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import audit, clock, notify, optout, workflow
from .models import (Interaction, Lead, LeadMerge, OptOut, PublicInbox, ReviewExtra,
                     ReviewItem, StopFlag, User)
from .protect import Protector
from .scrub import scrub
from .workflow import Refused

log = logging.getLogger("educrm")
WHATSAPP_WINDOW = timedelta(hours=24)


# ---- adapters: one per channel, all with the same interface ----

class Adapter:
    """A channel. To connect a real provider, subclass and replace deliver()."""

    def __init__(self, label, kind="text", address=None, simulated=False, needs_text=True):
        self.label = label
        self.kind = kind
        self.address = address  # "phone", "email", or None if we cannot send on it
        self.simulated = simulated
        self.needs_text = needs_text

    queued = False  # True if a background worker sends it, not the page

    def refuses(self, address: str) -> str | None:
        """Why this address may not be used, if it may not."""
        return None

    def deliver(self, address: str, text: str) -> str:
        """Send to a full number or email, and return a status. Never log the address."""
        raise NotImplementedError


class Simulated(Adapter):
    def __init__(self, label, **options):
        super().__init__(label, simulated=True, **options)

    def deliver(self, address: str, text: str) -> str:
        return "delivered"  # nothing leaves this computer


ADAPTERS = {
    "whatsapp": Simulated("WhatsApp", address="phone"),
    "sms": Simulated("SMS", address="phone"),
    "email": Simulated("Email", address="email"),
    "call": Simulated("Call", kind="call", address="phone", needs_text=False),
    "video": Simulated("Video", kind="video", address="phone", needs_text=False),
    # Inbound only. The website shows nothing back, so replies use another channel.
    "webchat": Adapter("Web chat"),
    "webform": Adapter("Web form", kind="enquiry"),
    "walkin": Adapter("Walk-in", kind="visit"),
}
WEB = ("webchat", "webform")  # anyone can type any number there


def adapter_for(settings, channel: str) -> Adapter | None:
    """The real adapter where one is set up, otherwise the simulated one."""
    if channel == "email" and settings.email_on:
        from .mail import RealEmail
        return RealEmail(settings)
    return ADAPTERS.get(channel)


# WhatsApp templates: the only thing allowed outside the 24-hour window.
TEMPLATES = {
    "follow_up": "Hello, thank you for your interest in our courses. "
                 "Reply to this message to talk to your admission counsellor.",
    "visit": "Hello, you are welcome to visit our campus. Reply to choose a day.",
    "documents": "Hello, some documents are still needed for your application. "
                 "Reply to this message for the list.",
}


# ---- reading ----

def timeline(db: Session, lead: Lead) -> list[Interaction]:
    return db.scalars(select(Interaction).where(Interaction.lead_id == lead.id)
                      .order_by(Interaction.created_at.desc(), Interaction.id.desc())
                      .limit(100)).all()


def opt_out_of(db: Session, lead_id: int) -> OptOut | None:
    return db.get(OptOut, lead_id)


def whatsapp_window_ends(db: Session, lead: Lead) -> datetime | None:
    """When free-form WhatsApp replies stop being allowed; None if they already have."""
    last = db.scalar(select(func.max(Interaction.created_at)).where(
        Interaction.lead_id == lead.id, Interaction.channel == "whatsapp",
        Interaction.direction == "in", Interaction.from_hash == lead.phone_hash))
    if last is None or clock.now() - last >= WHATSAPP_WINDOW:
        return None
    return last + WHATSAPP_WINDOW


# ---- outbound ----

def why_not(db: Session, lead: Lead, adapter: Adapter, address: str) -> Refused | None:
    """The rule that blocks this channel now, if any."""
    if opt_out_of(db, lead.id):
        return Refused("opted_out", "This student has opted out. No channel may be used until "
                                    "the student writes START.")
    if workflow.held_for_guardian(db, lead.id):
        return Refused("guardian_consent", "This student is under 18. Record a guardian's "
                                           "consent before making contact.")
    if not address:
        what = "a phone number" if adapter.address == "phone" else "an email address"
        return Refused("no_address", f"This student has not given {what}.")
    if text := adapter.refuses(address):
        return Refused("not_allowed", text)
    return None


def send(db: Session, settings, protector: Protector, user: User | None, lead: Lead,
         channel: str, text: str = "", template: str = "", automatic: bool = False) -> Interaction:
    """Contact a lead. The caller has checked that the user may, and commits.
    `user` is None only for automatic messages."""
    adapter = adapter_for(settings, channel)
    if adapter is None or adapter.address is None:
        raise Refused("not_outbound", "You cannot send on that channel.")
    address = protector.decrypt(lead.phone_enc if adapter.address == "phone" else lead.email_enc)
    blocked = why_not(db, lead, adapter, address)
    if blocked:
        raise blocked

    kind = adapter.kind
    if template:
        if channel != "whatsapp" or template not in TEMPLATES:
            raise Refused("bad_template", "That template is not available.")
        kind, body = "template", TEMPLATES[template]
    else:
        # Scrubbed before sending too: nobody can move a student to a private number.
        body = scrub(text)
        if adapter.needs_text and not body:
            raise Refused("empty", "Write a message first.")
        if channel == "whatsapp" and whatsapp_window_ends(db, lead) is None:
            raise Refused("outside_24h", "The student has not written on WhatsApp in the last "
                                         "24 hours. Send a template instead.")
        if automatic:
            kind = "automatic"

    status = "sending" if adapter.queued else adapter.deliver(address, body)
    item = _add(db, lead.id, channel, "out", kind, body, status, adapter.simulated,
                user.id if user else None)
    if adapter.queued:
        from . import mail
        mail.queue(db, settings, item)
    audit.append(db, settings.audit_key, "channel.sent", actor_id=user.id if user else None,
                 lead_id=lead.id,
                 detail=f"{channel} {kind} interaction={item.id}")
    return item


def log_visit(db: Session, settings, user: User, lead: Lead, note: str) -> Interaction:
    item = _add(db, lead.id, "walkin", "in", "visit", scrub(note), "recorded", False, user.id)
    audit.append(db, settings.audit_key, "channel.received", actor_id=user.id, lead_id=lead.id,
                 detail=f"walkin visit interaction={item.id}")
    return item


def _add(db, lead_id, channel, direction, kind, body, status, simulated,
         actor_id=None, created_at=None, from_hash="") -> Interaction:
    item = Interaction(lead_id=lead_id, channel=channel, direction=direction, kind=kind,
                       body=body, status=status, simulated=simulated, actor_id=actor_id,
                       from_hash=from_hash, created_at=created_at or clock.now())
    db.add(item)
    db.flush()
    return item


# ---- opt-out ----

START = {"start", "opt in", "optin", "resume"}


def _keyword(text: str) -> str:
    return " ".join(re.sub(r"[^a-z\s]", "", (text or "")[:200].lower()).split())


def opt_out(db: Session, settings, lead_id: int, source: str, actor_id=None) -> None:
    if opt_out_of(db, lead_id) is None:
        db.add(OptOut(lead_id=lead_id, source=source, created_at=clock.now()))
        audit.append(db, settings.audit_key, "optout.added", actor_id=actor_id,
                     lead_id=lead_id, detail=source)
        workflow.record_consent(db, settings, lead_id, "contact", False, source, actor_id)
    clear_flag(db, lead_id)


def flag_of(db: Session, lead_id: int) -> StopFlag | None:
    return db.get(StopFlag, lead_id)


def flag(db: Session, settings, lead_id: int, source: str, actor_id=None) -> None:
    """The message may ask us to stop. Contact stays open until a person decides."""
    if flag_of(db, lead_id) is None and opt_out_of(db, lead_id) is None:
        db.add(StopFlag(lead_id=lead_id, created_at=clock.now()))
        audit.append(db, settings.audit_key, "optout.flagged", actor_id=actor_id,
                     lead_id=lead_id, detail=source)
        db.flush()


def clear_flag(db: Session, lead_id: int) -> bool:
    row = flag_of(db, lead_id)
    if row:
        db.delete(row)
        db.flush()
    return row is not None


def _opt_in(db, settings, lead_id, source, actor_id) -> None:
    row = opt_out_of(db, lead_id)
    if row:
        db.delete(row)
        audit.append(db, settings.audit_key, "optout.removed", actor_id=actor_id,
                     lead_id=lead_id, detail=source)
        workflow.record_consent(db, settings, lead_id, "contact", True, source, actor_id)


# ---- identity ----

def valid_phone(phone: str) -> bool:
    return 10 <= len(re.sub(r"\D", "", phone or "")) <= 15


def valid_email(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+", (email or "").strip()))


def current_id(db, lead_id: int) -> int:
    """Follow merges to the record in use now."""
    while row := db.get(LeadMerge, lead_id):
        lead_id = row.into_id
    return lead_id


def match(db: Session, protector: Protector, phone: str, email: str) -> tuple[str, list[int]]:
    """Return ("one" | "new_contact" | "several" | "conflict", lead IDs)."""
    by_phone, by_email = (
        {current_id(db, i) for i in db.scalars(select(Lead.id).where(column == value))}
        if given else set()
        for given, column, value in (
            (phone, Lead.phone_hash, protector.phone_hash(phone)),
            (email, Lead.email_hash, protector.email_hash(email))))
    found = by_phone | by_email
    ids = sorted(found)
    if not found:
        return "new_contact", []
    if len(found) > 1:
        # Two single matches that disagree, or a number shared by several leads.
        return ("conflict" if len(by_phone) == len(by_email) == 1 else "several"), ids
    # One lead. If the other detail was given, is unknown to us, and the lead
    # already has a different one, it may be a sibling using the same phone.
    lead = db.get(Lead, ids[0])
    known_phone = protector.decrypt(lead.phone_enc)
    known_email = protector.decrypt(lead.email_enc)
    if (phone and not by_phone and known_phone) or (email and not by_email and known_email):
        return "conflict", ids
    return "one", ids


def merge(db: Session, settings, protector: Protector, keep: Lead, drop: Lead,
          confirmed_by: User | None = None) -> None:
    """Move `drop` into `keep`. Without a team lead's confirmation, both the
    phone and the email must be present and match."""
    if keep.id == drop.id or db.get(LeadMerge, keep.id) or db.get(LeadMerge, drop.id):
        raise Refused("bad_merge", "Choose two different current leads.")
    same = (keep.phone_hash == drop.phone_hash and keep.email_hash == drop.email_hash
            and protector.decrypt(keep.phone_enc) and protector.decrypt(keep.email_enc))
    if not same and confirmed_by is None:
        raise Refused("needs_confirmation", "A team lead must confirm this merge.")
    db.execute(update(Interaction).where(Interaction.lead_id == drop.id).values(lead_id=keep.id))
    workflow.merge_details(db, keep, drop)
    db.add(LeadMerge(lead_id=drop.id, into_id=keep.id, created_at=clock.now()))
    db.flush()
    audit.append(db, settings.audit_key, "lead.merged", lead_id=keep.id,
                 actor_id=confirmed_by.id if confirmed_by else None,
                 detail=f"from={drop.id} {'confirmed' if confirmed_by else 'exact_match'}")
    if opt_out_of(db, drop.id):
        opt_out(db, settings, keep.id, "merge", confirmed_by.id if confirmed_by else None)
    elif clear_flag(db, drop.id):
        flag(db, settings, keep.id, "merge", confirmed_by.id if confirmed_by else None)


# ---- inbound ----

def receive(db: Session, settings, protector: Protector, channel: str, **fields) -> None:
    """Take in one message or call. Returns nothing on purpose: telling the
    caller what matched would let them look people up by number. Caller commits."""
    take_in(db, settings, protector, channel, **fields)


def take_in(db: Session, settings, protector: Protector, channel: str, *, phone="", email="",
            text="", name="", course="", city="", age=None, consent=False, simulated=False,
            actor_id=None, created_at=None, lead_id=None, trusted=None,
            automatic=False) -> Interaction | None:
    """Returns the timeline item, or None if it went to the review queue.

    lead_id    already known to be theirs, so no matching is needed
    trusted    False if anyone could have claimed to be this sender
    automatic  written by a machine (out of office): shown, but it changes nothing
    """
    trusted, new = channel not in WEB if trusted is None else trusted, False
    adapter = ADAPTERS[channel]
    phone = phone if valid_phone(phone) else ""
    email = email.strip() if valid_email(email) else ""
    if not phone and not email:
        raise Refused("no_sender", "Give a valid phone number or email.")
    body, wish = scrub(text), None if automatic else optout.read(text)
    reason, ids = ("one", [lead_id]) if lead_id else match(db, protector, phone, email)
    if automatic and reason != "one":
        return None  # a machine is not a new student

    if len(ids) > 1:  # exact duplicates join up by themselves
        leads = [db.get(Lead, i) for i in ids]
        if len({(x.phone_hash, x.email_hash) for x in leads}) == 1:
            try:
                for other in leads[1:]:
                    merge(db, settings, protector, leads[0], other)
                reason, ids = match(db, protector, phone, email)
            except Refused:
                pass  # no email or phone on file: a team lead decides

    if reason == "new_contact" and wish != "stop" and (owner := workflow.least_busy(db)):
        lead = _new_lead(db, settings, protector, owner, phone, email, name, course, city,
                         actor_id, "allocated")
        reason, ids, new = "one", [lead.id], True

    if wish == "stop":  # honoured at once, for everyone it could be
        for lead_id in ids:
            opt_out(db, settings, lead_id, channel, actor_id)
    if reason == "one":
        # Someone unproven cannot undo an opt-out.
        if _keyword(text) in START and trusted and not automatic:
            _opt_in(db, settings, ids[0], channel, actor_id)
        item = _add(db, ids[0], channel, "in", adapter.kind, body, "received", simulated,
                    created_at=created_at,
                    from_hash=protector.phone_hash(phone) if phone else "")
        audit.append(db, settings.audit_key, "channel.received", actor_id=actor_id,
                     lead_id=ids[0], detail=f"{channel} {adapter.kind} interaction={item.id}")
        if automatic:
            item.status = "automatic reply"
            return item
        _said_about_self(db, settings, ids[0], channel, age, consent)
        if wish == "unsure":
            flag(db, settings, ids[0], channel, actor_id)
        workflow.student_wrote(db, ids[0])
        if not new:  # a new student was already announced as given to the counsellor
            notify.tell(db, db.get(Lead, ids[0]).owner_id, "replied", ids[0])
        return item
    row = ReviewItem(
        reason=reason, candidates=",".join(map(str, ids[:40])), channel=channel,
        kind=adapter.kind, body=body, simulated=simulated, name=scrub(name, 100),
        course=scrub(course, 80), city=scrub(city, 50), phone_enc=protector.encrypt(phone),
        email_enc=protector.encrypt(email), wants_stop=wish == "stop", status="open",
        created_at=created_at or clock.now())
    db.add(row)
    db.flush()
    db.add(ReviewExtra(item_id=row.id, age=age, consent=consent))
    audit.append(db, settings.audit_key, "review.queued", actor_id=actor_id,
                 detail=f"{reason} {channel} review={row.id}")


def _said_about_self(db, settings, lead_id, channel, age, consent) -> None:
    """Age and consent from a website form. Unverified, so an age is used only
    if we have none, and consent never undoes an opt-out."""
    if age is not None and workflow.details(db, lead_id).age is None:
        workflow.set_age(db, settings, lead_id, age)
    if consent and opt_out_of(db, lead_id) is None:
        workflow.record_consent(db, settings, lead_id, "contact", True, channel)


def _new_lead(db, settings, protector, owner, phone, email, name, course, city,
              actor_id, why) -> Lead:
    lead = Lead(full_name=scrub(name, 100) or "Name not given", city=scrub(city, 50) or "Not given",
                course=scrub(course, 80) or "Not given", stage="New",
                phone_enc=protector.encrypt(phone), phone_hash=protector.phone_hash(phone),
                email_enc=protector.encrypt(email), email_hash=protector.email_hash(email),
                team_id=owner.team_id, owner_id=owner.id, created_at=clock.now())
    db.add(lead)
    db.flush()
    workflow.details(db, lead.id)  # due today
    workflow.reached(db, lead.id)
    audit.append(db, settings.audit_key, "lead.created", actor_id=actor_id, lead_id=lead.id,
                 detail=f"{why} owner={owner.id}")
    if owner.id != actor_id:
        notify.tell(db, owner.id, "assigned", lead.id)
    return lead


def collect_public(db: Session, settings, protector: Protector) -> None:
    """Move website submissions from the drop box into the CRM, and commit."""
    rows = db.scalars(select(PublicInbox).order_by(PublicInbox.id).limit(50)).all()
    for row in rows:
        try:
            with db.begin_nested():
                data = json.loads(protector.decrypt(row.payload_enc))
                receive(db, settings, protector, data.pop("channel"),
                        created_at=row.created_at, **data)
        except Exception as error:  # one bad row must not block the CRM
            log.error("Dropped website submission %s: %s", row.id, type(error).__name__)
        db.delete(row)
    db.commit()


# ---- review queue decisions ----

def attach(db: Session, settings, protector: Protector, item: ReviewItem, lead: Lead,
           user: User) -> None:
    phone = protector.decrypt(item.phone_enc)
    row = _add(db, lead.id, item.channel, "in", item.kind, item.body, "received", item.simulated,
               created_at=item.created_at,
               from_hash=protector.phone_hash(phone) if phone else "")
    if item.wants_stop:
        opt_out(db, settings, lead.id, item.channel, user.id)
    elif optout.read(item.body) == "unsure":
        flag(db, settings, lead.id, item.channel, user.id)
    extra = db.get(ReviewExtra, item.id)
    if extra:
        _said_about_self(db, settings, lead.id, item.channel, extra.age, extra.consent)
    workflow.student_wrote(db, lead.id)
    if lead.owner_id != user.id:
        notify.tell(db, lead.owner_id, "replied", lead.id)
    item.status = "done"
    audit.append(db, settings.audit_key, "review.attached", actor_id=user.id, lead_id=lead.id,
                 detail=f"review={item.id} interaction={row.id}")


def create_lead(db: Session, settings, protector: Protector, item: ReviewItem, owner: User,
                user: User) -> Lead:
    phone, email = protector.decrypt(item.phone_enc), protector.decrypt(item.email_enc)
    lead = _new_lead(db, settings, protector, owner, phone, email, item.name, item.course,
                     item.city, user.id, f"review={item.id}")
    attach(db, settings, protector, item, lead, user)
    # The same person's other waiting messages now have a home.
    for other in db.scalars(select(ReviewItem).where(
            ReviewItem.status == "open", ReviewItem.reason == "new_contact")).all():
        if match(db, protector, protector.decrypt(other.phone_enc),
                 protector.decrypt(other.email_enc)) == ("one", [lead.id]):
            attach(db, settings, protector, other, lead, user)
    return lead
