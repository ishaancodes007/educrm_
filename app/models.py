from datetime import date, datetime

from sqlalchemy import DDL, ForeignKey, String, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ROLES = ("counsellor", "team_lead", "manager")


class Base(DeclarativeBase):
    pass


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    team: Mapped[Team | None] = relationship(lazy="joined")


class StaffState(Base):
    """Whether an account may sign in, and whether its password must be changed."""
    __tablename__ = "staff_states"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    active: Mapped[bool]
    must_change: Mapped[bool]


class LoginGuard(Base):
    """Wrong passwords for one username (as a keyed hash) or one computer."""
    __tablename__ = "login_guards"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int]
    last_at: Mapped[datetime]
    locked_until: Mapped[datetime | None]


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(50))
    course: Mapped[str] = mapped_column(String(80))
    stage: Mapped[str] = mapped_column(String(30))
    phone_enc: Mapped[str] = mapped_column(String(200))  # Fernet ciphertext
    phone_hash: Mapped[str] = mapped_column(String(64), index=True)  # HMAC, for matching
    email_enc: Mapped[str] = mapped_column(String(300))
    email_hash: Mapped[str] = mapped_column(String(64), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime]
    owner: Mapped[User] = relationship()


class Device(Base):
    """An office computer, known by its client certificate."""
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 of the certificate
    name: Mapped[str] = mapped_column(String(60))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | revoked
    created_at: Mapped[datetime]
    owner: Mapped[User] = relationship(lazy="joined")


class Interaction(Base):
    """One item on a lead's timeline, whatever the channel."""
    __tablename__ = "interactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    kind: Mapped[str] = mapped_column(String(20))  # text | template | call | video | visit | enquiry
    body: Mapped[str] = mapped_column(String(2000))  # already scrubbed
    status: Mapped[str] = mapped_column(String(20))
    simulated: Mapped[bool]
    # Keyed hash of the sender's number, for WhatsApp's 24-hour rule.
    from_hash: Mapped[str] = mapped_column(String(64), default="")
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]
    actor: Mapped[User | None] = relationship(lazy="joined")


class MailItem(Base):
    """A real email behind a timeline item: its ID, and whether it went."""
    __tablename__ = "mail_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    interaction_id: Mapped[int | None] = mapped_column(ForeignKey("interactions.id"), index=True)
    message_id: Mapped[str] = mapped_column(String(300), index=True)
    outgoing: Mapped[bool]
    state: Mapped[str] = mapped_column(String(10), index=True)  # queued | sending | sent | failed | received
    reason: Mapped[str] = mapped_column(String(20))
    verified: Mapped[bool]  # it answers a message that we sent to this very address


class AutoSent(Base):
    """One automatic message, or the decision not to send it. The key makes it happen once."""
    __tablename__ = "auto_sent"
    once: Mapped[str] = mapped_column(String(80), primary_key=True)
    rule: Mapped[str] = mapped_column(String(20))
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"))
    result: Mapped[str] = mapped_column(String(20))  # sent | handed over
    created_at: Mapped[datetime]


class AgreedPlan(Base):
    """A day that a person chose for the next call or visit, not one the system filled in."""
    __tablename__ = "agreed_plans"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    on: Mapped[date]
    at: Mapped[datetime]


class StaffNotice(Base):
    """A notification for one member of staff."""
    __tablename__ = "staff_notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"))
    extra: Mapped[str] = mapped_column(String(100))
    once: Mapped[str | None] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime]
    read_at: Mapped[datetime | None]


class GivenPromise(Base):
    """What somebody promised a student. Discounts and waivers wait for a decision."""
    __tablename__ = "given_promises"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(String(200))
    amount: Mapped[int | None]
    ends_on: Mapped[date]
    state: Mapped[str] = mapped_column(String(10), index=True)  # none, waiting, approved, refused
    made_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    made_at: Mapped[datetime]
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]


class SheetItem(Base):
    """One fact on the course sheet. An empty course name means it is for every course."""
    __tablename__ = "sheet_items"
    course: Mapped[str] = mapped_column(String(80), primary_key=True)
    field: Mapped[str] = mapped_column(String(20), primary_key=True)
    text: Mapped[str] = mapped_column(String(300))


class SystemState(Base):
    """Small facts about this installation, such as how far the inbox has been read."""
    __tablename__ = "system_state"
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    value: Mapped[int]


class LeadDetail(Base):
    """Working details of a lead: next action and age."""
    __tablename__ = "lead_details"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    next_on: Mapped[date | None] = mapped_column(index=True)  # None once the lead is closed
    age: Mapped[int | None]
    age_on: Mapped[date | None]  # when the age was recorded


class StageSince(Base):
    """When a lead reached its present stage."""
    __tablename__ = "stage_since"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    at: Mapped[datetime]


class ConsentRecord(Base):
    """What was agreed to, when and how; withdrawals are rows too."""
    __tablename__ = "consent_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # contact | guardian
    given: Mapped[bool]
    how: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]
    actor: Mapped[User | None] = relationship(lazy="joined")


class OptOut(Base):
    """A student who must not be contacted, on any channel."""
    __tablename__ = "opt_outs"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    source: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime]


class StopFlag(Base):
    """A message that may be a request to stop. A person decides."""
    __tablename__ = "stop_flags"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    created_at: Mapped[datetime]


class LeadMerge(Base):
    """lead_id was merged into into_id. The old row stays, so its number still matches."""
    __tablename__ = "lead_merges"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    into_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    created_at: Mapped[datetime]


class ReviewItem(Base):
    """An inbound item that could not be matched to one lead with certainty."""
    __tablename__ = "review_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    reason: Mapped[str] = mapped_column(String(20))  # new_contact | several | conflict
    candidates: Mapped[str] = mapped_column(String(400))  # lead IDs, comma separated
    channel: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(String(2000))  # already scrubbed
    simulated: Mapped[bool]
    name: Mapped[str] = mapped_column(String(100))
    course: Mapped[str] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(50))
    phone_enc: Mapped[str] = mapped_column(String(200))
    email_enc: Mapped[str] = mapped_column(String(300))
    wants_stop: Mapped[bool]
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | done
    created_at: Mapped[datetime]


class ReviewExtra(Base):
    """What the website form said about age and consent, kept with a review item."""
    __tablename__ = "review_extras"
    item_id: Mapped[int] = mapped_column(ForeignKey("review_items.id"), primary_key=True)
    age: Mapped[int | None]
    consent: Mapped[bool]


class PublicInbox(Base):
    """Drop box for the public website, which may insert here and read nothing."""
    __tablename__ = "public_inbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    payload_enc: Mapped[str] = mapped_column(String(16000))  # Fernet ciphertext of JSON
    created_at: Mapped[datetime]


class UserSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[str] = mapped_column(String(26), index=True)  # ISO 8601 UTC
    actor_id: Mapped[int | None] = mapped_column(index=True)
    action: Mapped[str] = mapped_column(String(30))
    lead_id: Mapped[int | None]
    detail: Mapped[str] = mapped_column(String(400))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


# The database itself refuses to change or remove audit rows.
for _op in ("UPDATE", "DELETE"):
    event.listen(
        AuditEvent.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER audit_no_{_op.lower()} BEFORE {_op} ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END"
        ),
    )
