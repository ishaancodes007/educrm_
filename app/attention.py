"""Who needs attention, and why, in words.

Fixed rules, strongest first. There is no score: nothing here was learned from
real results, so a number would only pretend to know more than the reason does.
"""
import re
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import access, channels, clock, words, workflow
from .models import Interaction, Lead, LeadDetail, OptOut, StageSince, StopFlag, User

# Every threshold in one place.
OPENS, CLOSES = 10, 19      # office hours in India, Monday to Saturday
REPLY_HOURS = 4             # office hours a student may wait for a reply
APPLY_DAYS = 3              # after "I will apply"
CALLS = 3                   # unanswered in a row
PAY_DAYS = 7                # after applying
QUIET_DAYS = 10             # without contact, at Counselled or later
SHOWN = 5                   # students on the Today page
FINDINGS = 3                # sentences for a team lead or the manager
SMALLEST_GROUP = 20         # smaller groups are not compared

# rule: what a team lead reads about one student, and about several
RULES = {
    "stop": ("student may be asking us to stop", "students may be asking us to stop"),
    "waiting": (f"student has waited more than {REPLY_HOURS} office hours for a reply",
                f"students have waited more than {REPLY_HOURS} office hours for a reply"),
    "will_apply": (f"student said they will apply, and has not in {APPLY_DAYS} days",
                   f"students said they will apply, and have not in {APPLY_DAYS} days"),
    "money": ("student asked about fees, a scholarship or the hostel, without an answer",
              "students asked about fees, a scholarship or the hostel, without an answer"),
    "calls": (f"student did not answer {CALLS} calls in a row",
              f"students did not answer {CALLS} calls in a row"),
    "unpaid": (f"student applied {PAY_DAYS} days ago or more, and has not paid",
               f"students applied {PAY_DAYS} days ago or more, and have not paid"),
    "quiet": (f"student at Counselled or later has had no contact for {QUIET_DAYS} days",
              f"students at Counselled or later have had no contact for {QUIET_DAYS} days"),
}
_MONEY = re.compile(r"\b(fees?|scholarships?|hostel|waiver|discount|inst?all?ments?|concession)\b"
                    r"|फीस|फ़ीस|शुल्क|छात्रवृत्ति|शिष्यवृत्ती|हॉस्टल|होस्टल|छात्रावास|वसतिगृह", re.I)
WRITTEN = ("whatsapp", "sms", "email", "webchat", "webform")


def office_hours(start: datetime, end: datetime) -> float:
    """Hours between two moments (UTC) in which the office was open."""
    start, end, total = words.to_ist(start), words.to_ist(end), 0.0
    day = start.date()
    while day <= end.date():
        if day.weekday() != 6:  # closed on Sundays
            opens, closes = (datetime.combine(day, time(hour)) for hour in (OPENS, CLOSES))
            total += max((min(end, closes) - max(start, opens)).total_seconds(), 0) / 3600
        day += timedelta(days=1)
    return total


def _answers(item: Interaction) -> bool:
    """Whether a person of ours really got back to the student."""
    return (item.direction == "out" and item.kind != "automatic"
            and item.status not in ("No answer", "not sent"))


def _days(count: int) -> str:
    return f"{count} day{'' if count == 1 else 's'}"


def reasons(items, stage: str, flagged: bool, since: datetime | None) -> list[dict]:
    """Every rule that applies to one student, strongest first. `items` is newest first."""
    now, found = clock.now(), []

    def add(rule, margin, short, full, weight):
        found.append({"rule": rule, "margin": margin, "short": short, "full": full,
                      "weight": weight, "late": rule in ("stop", "waiting")})

    if flagged:
        add("stop", "Now", "May be asking us to stop", "This message may be a request to stop", 0)

    unanswered = []  # what the student wrote since we last got back to them
    for item in items:
        if _answers(item):
            break
        if item.direction == "in" and item.channel in WRITTEN and item.status != "automatic reply":
            unanswered.append(item)
    if unanswered:
        waited = office_hours(unanswered[-1].created_at, now)
        if waited > REPLY_HOURS:
            text = f"{int(waited)} office hours"
            add("waiting", f"{int(waited)} h", "Waiting for a reply",
                f"Has waited {text} for a reply", waited)

    said = next((i for i in items if i.status == "Will apply"), None)
    if said and workflow.STAGES.index(stage) < workflow.STAGES.index("Applied"):
        days = (now - said.created_at).days
        if days >= APPLY_DAYS:
            add("will_apply", _days(days), "Said they will apply, and has not",
                f"Said they will apply {_days(days)} ago, and has not", days)

    if any(_MONEY.search(i.body) for i in unanswered):
        asked = next(i for i in reversed(unanswered) if _MONEY.search(i.body))
        minutes = (now - asked.created_at).total_seconds() / 60
        add("money", words.near_day(words.to_ist(asked.created_at).date()).capitalize(),
            "Asked about money or hostel, no answer yet",
            "Asked about fees, a scholarship or the hostel, and nobody has answered", minutes)

    calls = [i for i in items if i.channel == "call" and i.direction == "out"]
    row = next((n for n, i in enumerate(calls) if i.status != "No answer"), len(calls))
    if row >= CALLS:
        other = next((i.channel for i in items
                      if i.direction == "in" and i.channel in ("whatsapp", "sms", "email")), None)
        hint = f"Try {channels.ADAPTERS[other].label}, they have used it" if other \
            else "Try a message instead"
        add("calls", f"{row} calls", f"No answer. {hint}", f"{row} calls in a row unanswered. {hint}",
            row)

    if stage == "Applied" and since and (now - since).days >= PAY_DAYS:
        days = (now - since).days
        add("unpaid", _days(days), "Applied, not paid yet", f"Applied {_days(days)} ago, not paid yet",
            days)

    if workflow.STAGES.index(stage) >= workflow.STAGES.index("Counselled"):
        touched = next((i.created_at for i in items
                        if i.kind != "automatic" and i.status != "not sent"), since)
        if touched and (now - touched).days >= QUIET_DAYS:
            days = (now - touched).days
            add("quiet", _days(days), "No contact either way", f"No contact either way for {_days(days)}",
                days)
    return found


def find(db: Session, user: User, lead_id: int | None = None) -> list[dict]:
    """Students this person may see who match a rule, most urgent first."""
    query = (access.visible_leads(user).where(Lead.stage.in_(workflow.OPEN),
                                              Lead.id.not_in(select(OptOut.lead_id))))
    if lead_id:
        query = query.where(Lead.id == lead_id)
    leads = db.execute(
        query.join(User, User.id == Lead.owner_id).join(LeadDetail, LeadDetail.lead_id == Lead.id)
        .outerjoin(StopFlag, StopFlag.lead_id == Lead.id)
        .outerjoin(StageSince, StageSince.lead_id == Lead.id)
        .with_only_columns(Lead.id, Lead.full_name, Lead.course, Lead.stage, Lead.owner_id,
                           User.full_name.label("owner"), StageSince.at.label("since"),
                           StopFlag.lead_id.label("flagged"), workflow.held_sql().label("held"))).all()
    talk = {lead.id: [] for lead in leads}
    said = (select(Interaction.lead_id, Interaction.channel, Interaction.direction, Interaction.kind,
                   Interaction.status, Interaction.body, Interaction.created_at)
            .order_by(Interaction.created_at.desc(), Interaction.id.desc()))
    for item in db.execute(said.where(Interaction.lead_id == lead_id) if lead_id else said):
        if item.lead_id in talk:
            talk[item.lead_id].append(item)
    order, found = list(RULES), []
    for lead in leads:
        why = reasons(talk[lead.id], lead.stage, lead.flagged is not None, lead.since)
        if not why:
            continue
        first = why[0]
        action = ("open" if lead.held or first["rule"] == "stop"
                  else "reply" if first["rule"] in ("waiting", "money", "calls") else "call")
        found.append({"id": lead.id, "name": lead.full_name, "course": lead.course,
                      "stage": lead.stage, "owner_id": lead.owner_id, "owner": lead.owner,
                      "action": action, "more": len(why) - 1, "why": why} | first)
    found.sort(key=lambda s: (order.index(s["rule"]), -s["weight"], s["id"]))
    return found


def findings(db: Session, user: User, found: list[dict]) -> list[dict]:
    """Up to three sentences for a team lead or the manager. Counts only, never a cause."""
    sizes = {}
    for owner_id in db.scalars(access.visible_leads(user).where(Lead.stage.in_(workflow.OPEN))
                               .with_only_columns(Lead.owner_id)):
        sizes[owner_id] = sizes.get(owner_id, 0) + 1
    comparable = {owner for owner, size in sizes.items() if size >= SMALLEST_GROUP}
    out = []
    for rule, (one, several) in RULES.items():
        mine = [s for s in found if any(w["rule"] == rule for w in s["why"])]
        if not mine:
            continue
        text, extra = f"{len(mine)} {one if len(mine) == 1 else several}.", ""
        owners = {}
        for student in mine:
            owners.setdefault((student["owner_id"], student["owner"]), []).append(student)
        (owner_id, owner), theirs = max(owners.items(), key=lambda pair: len(pair[1]))
        if len(comparable) > 1 and owner_id in comparable and len(theirs) > 1 \
                and 2 * len(theirs) >= len(mine):
            extra = (f"All are {owner}'s." if len(theirs) == len(mine)
                     else f"{len(theirs)} are {owner}'s.")
        out.append({"rule": rule, "count": len(mine), "text": text, "extra": extra})
    # A possible request to stop always comes first; the rest by how many there are.
    out.sort(key=lambda f: (f["rule"] != "stop", -f["count"]))
    return out[:FINDINGS]
