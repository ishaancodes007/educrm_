"""The pipeline: stages, next actions, allocation, age and consent."""
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, Integer, and_, cast, func, select, update
from sqlalchemy.orm import Session

from . import audit, clock
from .models import (AgreedPlan, AuditEvent, ConsentRecord, Interaction, Lead, LeadDetail, LeadMerge,
                     StageSince, StaffNotice, StaffState, User)
from .scrub import MAX_TEXT, scrub

STAGES = ("New", "Contacted", "Counselled", "Applied", "Paid", "Enrolled", "Dropped")
OPEN = STAGES[:5]  # these always have a next-action date
ADULT = 18

# One click after a call: label, stage it moves the lead up to, days to the next action.
OUTCOMES = {
    "no_answer": ("No answer", None, 1),
    "call_back": ("Call back later", "Contacted", 2),
    "counselled": ("Counselled", "Counselled", 3),
    "will_apply": ("Will apply", "Counselled", 1),
    "not_interested": ("Not interested", "Dropped", None),
}
# What each consent covers, and how it can be given to staff.
CONSENTS = {
    "contact": ("Contact about this admission enquiry",
                {"call": "Said yes on a call", "form": "Signed at the campus",
                 "message": "Wrote it in a message"}),
    "guardian": ("Guardian agrees to contact with this student",
                 {"form": "Guardian signed a form",
                  "code": "Code sent to the guardian (simulated)"}),
}
# Other ways, recorded by the system itself.
OTHER_WAYS = {"webform": "Ticked on the website (sender not verified)",
              "webchat": "Ticked in web chat (sender not verified)",
              "whatsapp": "WhatsApp message", "sms": "SMS message", "email": "Email message",
              "walkin": "At the front desk", "call": "On a call", "video": "On a video call",
              "staff": "Told a staff member", "merge": "Carried over from a merged lead"}


class Refused(Exception):
    """A rule stopped the action. `code` goes to the audit log, `text` to the screen."""

    def __init__(self, code, text):
        super().__init__(code)
        self.code, self.text = code, text


# ---- details ----

def details(db: Session, lead_id: int) -> LeadDetail:
    row = db.get(LeadDetail, lead_id)
    if row is None:
        row = LeadDetail(lead_id=lead_id, next_on=clock.today())
        db.add(row)
        db.flush()
    return row


def upgrade(db: Session) -> None:
    """Bring leads from earlier stages up to date. Safe to run at every start."""
    db.execute(update(Lead).where(Lead.stage == "Interested").values(stage="Counselled"))
    missing = db.scalars(select(Lead).where(Lead.id.not_in(select(LeadDetail.lead_id)))).all()
    for lead in missing:  # spread over a week, not all due on one day
        due = clock.today() + timedelta(days=lead.id % 7) if lead.stage in OPEN else None
        db.add(LeadDetail(lead_id=lead.id, next_on=due))
    undated = db.execute(select(Lead.id, Lead.created_at)
                         .where(Lead.id.not_in(select(StageSince.lead_id)))).all()
    if undated:
        moved = dict(db.execute(select(AuditEvent.lead_id, func.max(AuditEvent.ts))
                                .where(AuditEvent.action == "lead.stage")
                                .group_by(AuditEvent.lead_id)).all())
        for lead_id, created in undated:
            at = datetime.fromisoformat(moved[lead_id]) if lead_id in moved else created
            db.add(StageSince(lead_id=lead_id, at=at))
    db.commit()


def reached(db: Session, lead_id: int, at: datetime | None = None) -> None:
    """Note when a lead reached its present stage."""
    row = db.get(StageSince, lead_id) or StageSince(lead_id=lead_id)
    row.at = at or clock.now()
    db.add(row)


# ---- stage and next action ----

def set_stage(db: Session, settings, user: User, lead: Lead, stage: str,
              next_on: date | None = None, agreed: bool | None = None) -> None:
    """Move a lead. Open stages get a next-action date; closed ones have none.
    `agreed`: whether a person chose the date; by default, whenever one is given."""
    if stage not in STAGES:
        raise Refused("bad_stage", "Choose a stage from the list.")
    row, today = details(db, lead.id), clock.today()
    if next_on and not today <= next_on <= today + timedelta(days=365):
        raise Refused("bad_date", "The next action must be between today and a year from now.")
    if stage in OPEN:
        row.next_on = next_on or max(row.next_on or today, today + timedelta(days=2))
        if agreed or next_on and agreed is None:
            db.merge(AgreedPlan(lead_id=lead.id, on=row.next_on, at=clock.now()))
    else:
        row.next_on = None
    if stage != lead.stage:
        audit.append(db, settings.audit_key, "lead.stage", actor_id=user.id, lead_id=lead.id,
                     detail=f"{lead.stage} to {stage}")
        lead.stage = stage
        reached(db, lead.id)


def effect(stage: str, outcome: str) -> tuple[str, date | None]:
    """The stage and next action an outcome leads to, unless the counsellor says otherwise."""
    _label, target, days = OUTCOMES[outcome]
    # An outcome never moves a student backwards; only "Dropped" can close one.
    if target and (target == "Dropped" or STAGES.index(target) > STAGES.index(stage)):
        stage = target
    return stage, clock.today() + timedelta(days=days) if days and stage in OPEN else None


def call_outcome(db: Session, settings, user: User, lead: Lead, outcome: str, note: str = "",
                 stage: str = "", next_on: date | None = None) -> None:
    if outcome not in OUTCOMES:
        raise Refused("bad_outcome", "Choose an outcome from the list.")
    call = open_call(db, lead)
    if call is None:
        raise Refused("no_call", "There is no call waiting for an outcome.")
    usual_stage, usual_date = effect(lead.stage, outcome)
    set_stage(db, settings, user, lead, stage or usual_stage, next_on or usual_date,
              agreed=next_on is not None or outcome == "call_back")
    call.status = OUTCOMES[outcome][0]
    if note := scrub(note):
        call.body = f"{call.body} {note}".strip()[:MAX_TEXT]
    audit.append(db, settings.audit_key, "call.outcome", actor_id=user.id, lead_id=lead.id,
                 detail=f"{outcome} interaction={call.id}")


def open_call(db: Session, lead: Lead) -> Interaction | None:
    """The latest call, if nobody has recorded its outcome yet."""
    call = db.scalar(select(Interaction).where(
        Interaction.lead_id == lead.id, Interaction.channel == "call")
        .order_by(Interaction.created_at.desc(), Interaction.id.desc()).limit(1))
    return call if call and call.status in ("delivered", "received") else None


def student_wrote(db: Session, lead_id: int) -> None:
    """An inbound message makes an open lead due today."""
    row = details(db, lead_id)
    if row.next_on:
        row.next_on = min(row.next_on, clock.today())


# ---- allocation ----

def working():
    """Counsellors whose accounts are switched on."""
    off = select(StaffState.user_id).where(StaffState.active.is_(False))
    return select(User).where(User.role == "counsellor", User.id.not_in(off))


def least_busy(db: Session, team_id: int | None = None) -> User | None:
    """The counsellor with the fewest open leads (lowest ID if equal)."""
    load = (select(Lead.owner_id, func.count().label("n"))
            .where(Lead.stage.in_(OPEN), Lead.id.not_in(select(LeadMerge.lead_id)))
            .group_by(Lead.owner_id).subquery())
    query = (working().outerjoin(load, load.c.owner_id == User.id)
             .order_by(func.coalesce(load.c.n, 0), User.id).limit(1))
    return db.scalar(query.where(User.team_id == team_id) if team_id else query)


def counsellors(db: Session, user: User) -> list[User]:
    """Those this team lead or manager may give leads to."""
    query = working().order_by(User.id)
    if user.role == "team_lead":
        query = query.where(User.team_id == user.team_id)
    elif user.role != "manager":
        return []
    return list(db.scalars(query))


def reassign(db: Session, settings, user: User, lead: Lead, owner_id: int,
             tell: bool = True) -> None:
    owner = next((c for c in counsellors(db, user) if c.id == owner_id), None)
    if owner is None:
        raise Refused("bad_owner", "Choose one of your counsellors.")
    if owner.id != lead.owner_id:
        audit.append(db, settings.audit_key, "lead.reassigned", actor_id=user.id, lead_id=lead.id,
                     detail=f"from={lead.owner_id} to={owner.id}")
        lead.owner_id, lead.team_id = owner.id, owner.team_id
        if tell:
            db.add(StaffNotice(user_id=owner.id, kind="assigned", lead_id=lead.id, extra="",
                               created_at=clock.now()))


# ---- age and consent ----

def age_now(row: LeadDetail) -> int | None:
    """Age when recorded, plus the full years since then."""
    if row.age is None:
        return None
    return row.age + (clock.today() - row.age_on).days // 366


def set_age(db: Session, settings, lead_id: int, age: int, user: User | None = None) -> None:
    if not 10 <= age <= 99:
        raise Refused("bad_age", "Give an age between 10 and 99.")
    row = details(db, lead_id)
    known = age_now(row)
    if known is not None and known < ADULT <= age and (user is None or user.role == "counsellor"):
        # Otherwise typing "18" would be a way around guardian consent.
        raise Refused("age_locked", "Only a team lead can change an under-18 to an adult.")
    row.age, row.age_on = age, clock.today()
    audit.append(db, settings.audit_key, "lead.age", lead_id=lead_id,
                 actor_id=user.id if user else None, detail="minor" if age < ADULT else "adult")


def record_consent(db: Session, settings, lead_id: int, kind: str, given: bool, how: str,
                   actor_id: int | None = None) -> None:
    """Records are only ever added, so the history stays."""
    db.add(ConsentRecord(lead_id=lead_id, kind=kind, given=given, how=how, actor_id=actor_id,
                         created_at=clock.now()))
    audit.append(db, settings.audit_key, "consent.given" if given else "consent.withdrawn",
                 actor_id=actor_id, lead_id=lead_id, detail=f"{kind} {how}")
    db.flush()


def consent_history(db: Session, lead_id: int) -> list[ConsentRecord]:
    return list(db.scalars(select(ConsentRecord).where(ConsentRecord.lead_id == lead_id)
                           .order_by(ConsentRecord.id.desc())))


def way(record: ConsentRecord) -> str:
    return CONSENTS[record.kind][1].get(record.how) or OTHER_WAYS.get(record.how, "")


def held_for_guardian(db: Session, lead_id: int) -> bool:
    """True if the student is under 18 and no guardian consent is in force."""
    age = age_now(details(db, lead_id))
    if age is None or age >= ADULT:
        return False
    latest = db.scalar(select(ConsentRecord.given).where(
        ConsentRecord.lead_id == lead_id, ConsentRecord.kind == "guardian")
        .order_by(ConsentRecord.id.desc()).limit(1))
    return not latest


def held_sql() -> ColumnElement[bool]:
    """held_for_guardian() for a query over leads joined with their details."""
    latest = (select(ConsentRecord.given).where(ConsentRecord.lead_id == LeadDetail.lead_id,
                                                ConsentRecord.kind == "guardian")
              .order_by(ConsentRecord.id.desc()).limit(1).correlate(LeadDetail).scalar_subquery())
    days = func.julianday(clock.today().isoformat()) - func.julianday(LeadDetail.age_on)
    age = LeadDetail.age + cast(days / 366, Integer)
    return and_(func.coalesce(age < ADULT, False), func.coalesce(latest, False).is_(False))


def merge_details(db: Session, keep: Lead, drop: Lead) -> None:
    """Keep the cautious value of each: the earlier action and the lower age."""
    ours, theirs = details(db, keep.id), details(db, drop.id)
    if ours.next_on and theirs.next_on:
        ours.next_on = min(ours.next_on, theirs.next_on)
    ages = [(age_now(r), r) for r in (ours, theirs) if r.age is not None]
    if ages:
        row = min(ages, key=lambda pair: pair[0])[1]
        ours.age, ours.age_on = row.age, row.age_on
    db.execute(update(ConsentRecord).where(ConsentRecord.lead_id == drop.id)
               .values(lead_id=keep.id))
