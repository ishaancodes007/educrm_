"""Notifications for staff, inside the CRM: who should know what.

A row holds only who, what kind and which student. The sentence is made when the
page is shown, and only for students that the person may still see.
"""
from datetime import timedelta

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from . import access, clock, watch, words, workflow
from .models import AuditEvent, Lead, LeadDetail, OptOut, StaffNotice, SystemState, User

SHOWN = 25
STUDENT = {  # about one student: {name}
    "replied": "{name} wrote to us.",
    "assigned": "{name} was given to you.",
    "late": "{name} should have been contacted by yesterday.",
    "promise": "A promise to {name} waits for your decision.",
    "promise_approved": "Your promise to {name} was approved.",
    "promise_refused": "Your promise to {name} was refused. Please tell them.",
    "held_back": "No automatic message went to {name}, because they had written to us. Please answer.",
}
OTHER = {  # about the office: {extra}
    "moved": "Students moved to you from a colleague who left: {extra}.",
    "unusual": "{extra} is viewing students in an unusual way.",
    "refused": "A computer was refused: {extra}.",
}
REFUSED = {"unknown_device": "it is not registered", "revoked_device": "it was revoked",
           "no_certificate": "it has no office certificate",
           "ip_not_allowed": "it is outside the office network"}


def tell(db: Session, user_id: int, kind: str, lead_id: int | None = None, extra: str = "",
         key: str | None = None) -> None:
    """Add a notification. With a key, only once ever. Without one, a student's unread
    notification of the same kind moves up instead of repeating."""
    if key:
        if db.scalar(select(StaffNotice.id).where(StaffNotice.once == key)):
            return
    elif lead_id:
        row = db.scalar(select(StaffNotice).where(
            StaffNotice.user_id == user_id, StaffNotice.kind == kind,
            StaffNotice.lead_id == lead_id, StaffNotice.read_at.is_(None)))
        if row:
            row.created_at = clock.now()
            return
    db.add(StaffNotice(user_id=user_id, kind=kind, lead_id=lead_id, extra=extra[:100], once=key,
                       created_at=clock.now()))
    db.flush()


def _mine(user: User):
    visible = access.visible_leads(user).with_only_columns(Lead.id)
    return select(StaffNotice).where(
        StaffNotice.user_id == user.id,
        or_(StaffNotice.lead_id.is_(None), StaffNotice.lead_id.in_(visible)))


def unread(db: Session, user: User) -> int:
    query = _mine(user).where(StaffNotice.read_at.is_(None))
    return db.scalar(select(func.count()).select_from(query.subquery()))


def opened(db: Session, user: User, lead_id: int) -> None:
    """Opening the student answers what the notifications about them said."""
    db.execute(update(StaffNotice).where(
        StaffNotice.user_id == user.id, StaffNotice.lead_id == lead_id,
        StaffNotice.read_at.is_(None)).values(read_at=clock.now()))


def check(db: Session) -> None:
    """What nobody clicked for: late follow-ups, unusual viewing and refused computers.
    Runs in the background; the caller commits."""
    today = clock.today()
    yesterday = today - timedelta(days=1)
    for lead_id, owner_id in db.execute(
            select(Lead.id, Lead.owner_id).join(LeadDetail, LeadDetail.lead_id == Lead.id)
            .where(Lead.stage.in_(workflow.OPEN), LeadDetail.next_on == yesterday,
                   Lead.id.not_in(select(OptOut.lead_id)))).all():
        tell(db, owner_id, "late", lead_id, key=f"late:{lead_id}:{yesterday}")

    managers = db.scalars(select(User.id).where(User.role == "manager")).all()
    found = [("unusual", row["who"], f"unusual:{row['id']}") for row in watch.unusual(db)]
    seen = db.get(SystemState, "gate_seen") or SystemState(name="gate_seen", value=0)
    last = seen.value
    for event_id, detail in db.execute(select(AuditEvent.id, AuditEvent.detail).where(
            AuditEvent.id > last, AuditEvent.action == "gate.refused").order_by(AuditEvent.id)).all():
        code = detail.partition(" ")[0]
        last = event_id
        if code in REFUSED:
            found.append(("refused", REFUSED[code], f"refused:{code}"))
    seen.value = last
    db.add(seen)
    for kind, extra, key in found:  # at most once a day each
        for manager in managers:
            tell(db, manager, kind, extra=extra, key=f"{key}:{manager}:{today}")


def when(moment) -> str:
    """Short enough for the margin: the time if it was today, otherwise the day."""
    day = words.to_ist(moment).date()
    return words.at(moment) if day == clock.today() else words.near_day(day).capitalize()


def add(app: FastAPI, crm) -> None:

    @app.get("/notifications")
    def notifications(request: Request, user: User = Depends(crm.current_user),
                      db: Session = Depends(crm.get_db)):
        refusal = crm.limited(request, db, user, "page=notifications")
        if refusal:
            return refusal
        rows = db.scalars(_mine(user).order_by(StaffNotice.created_at.desc(), StaffNotice.id.desc())
                          .limit(SHOWN)).all()
        leads = [r.lead_id for r in rows if r.lead_id]
        names = dict(db.execute(select(Lead.id, Lead.full_name).where(Lead.id.in_(leads))).all())
        shown = [{"id": r.lead_id, "name": names.get(r.lead_id, ""), "new": r.read_at is None,
                  "when": when(r.created_at), "office": r.lead_id is None and r.kind != "moved",
                  "text": STUDENT[r.kind].partition("{name}") if r.lead_id
                  else ("", "", OTHER[r.kind].format(extra=r.extra))} for r in rows]
        crm.record_view(request, db, "list.view", user, detail="page=notifications ids="
                        + ",".join(str(i) for i in dict.fromkeys(leads)))
        db.execute(update(StaffNotice).where(StaffNotice.id.in_([r.id for r in rows]),
                                             StaffNotice.read_at.is_(None))
                   .values(read_at=clock.now()))
        request.state.unread = unread(db, user)
        db.commit()
        return crm.page(request, "notifications.html", user=user, notices=shown)

    @app.get("/notifications/count")
    def count(request: Request, seen: int = Query(0, ge=0, le=10**6), here: int = Query(0, ge=0, le=1),
              user: User = Depends(crm.polling_user), db: Session = Depends(crm.get_db)):
        """Every open page asks now and then. Only a number comes back."""
        db.commit()
        if request.state.unread == seen:
            return Response(status_code=204)
        return crm.page(request, "_bell.html", here=here)
