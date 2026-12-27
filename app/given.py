"""The promise register: what we promised a student, who said it and who agreed.

A discount or fee waiver counts only after a team lead or the manager approves it,
and never the person who recorded it.
"""
from datetime import date, timedelta

from fastapi import Depends, FastAPI, Form, Path, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import access, ai_check, audit, clock, notify, words, workflow
from .models import GivenPromise, Lead, StaffState, User
from .scrub import scrub

MAX_ID = 2**63 - 1
KINDS = {"discount": "Discount", "waiver": "Fee waiver", "other": "Something else"}
MOST, LONGEST = 1_000_000, timedelta(days=366)
STATES = {"none": "no approval needed", "waiting": "not approved", "approved": "approved",
          "refused": "refused, not approved"}
SHOWN = 50


def may_decide(user: User, made: GivenPromise) -> bool:
    return user.role in ("team_lead", "manager") and made.state == "waiting" and made.made_by != user.id


def _active(db, *conditions) -> list[int]:
    off = select(StaffState.user_id).where(StaffState.active.is_(False))
    return list(db.scalars(select(User.id).where(User.id.not_in(off), *conditions)))


def record(db: Session, settings, user: User, lead: Lead, kind: str, text: str, amount: str, ends: str):
    text = " ".join(scrub(text, 200).split())
    if kind not in KINDS or not text:
        raise workflow.Refused("bad_promise", "Say what was promised.")
    # A discount written under "Something else" is still a discount.
    if kind == "other" and ai_check.OFFER.search(text):
        kind = "discount"
    amount = amount.replace(",", "").replace("₹", "").strip()
    if amount and not (amount.isascii() and amount.isdigit() and 0 < int(amount[:12]) <= MOST):
        raise workflow.Refused("bad_amount", f"Give the amount in whole rupees, up to {MOST:,}.")
    if kind != "other" and not amount:
        raise workflow.Refused("bad_amount", "A discount or fee waiver needs an amount in rupees.")
    try:
        ends_on = date.fromisoformat(ends)
    except ValueError:
        raise workflow.Refused("bad_date", "Give the date when the promise ends.")
    if not clock.today() <= ends_on <= clock.today() + LONGEST:
        raise workflow.Refused("bad_date", "The end date must be within the next year.")
    made = GivenPromise(lead_id=lead.id, kind=kind, text=text, amount=int(amount) if amount else None,
                        ends_on=ends_on, state="none" if kind == "other" else "waiting",
                        made_by=user.id, made_at=clock.now())
    db.add(made)
    db.flush()
    audit.append(db, settings.audit_key, "promise.made", actor_id=user.id, lead_id=lead.id,
                 detail=f"promise={made.id} {kind}")
    if made.state == "waiting":
        deciders = _active(db, User.role == "team_lead", User.team_id == lead.team_id, User.id != user.id) \
            or _active(db, User.role == "manager", User.id != user.id)
        for person in deciders:
            notify.tell(db, person, "promise", lead.id)


def decide(db: Session, settings, user: User, lead: Lead, number: int, answer: str) -> None:
    made = db.get(GivenPromise, number)
    if made is None or made.lead_id != lead.id or answer not in ("approved", "refused"):
        raise workflow.Refused("no_promise", "That promise does not exist.")
    if made.state != "waiting":
        raise workflow.Refused("decided", "This promise was already decided.")
    if not may_decide(user, made):
        raise workflow.Refused("not_allowed", "A team lead or the manager decides, and never "
                               "the person who recorded the promise.")
    if answer == "approved" and made.ends_on < clock.today():
        raise workflow.Refused("ended", "This promise has already ended, so it cannot be approved.")
    made.state, made.decided_by, made.decided_at = answer, user.id, clock.now()
    audit.append(db, settings.audit_key, f"promise.{answer}", actor_id=user.id, lead_id=lead.id,
                 detail=f"promise={made.id}")
    if made.made_by != user.id:
        notify.tell(db, made.made_by, f"promise_{answer}", lead.id)


def described(db: Session, user: User, lead_id: int) -> list[dict]:
    names = dict(db.execute(select(User.id, User.full_name)).all())
    return [{
        "id": p.id, "what": KINDS[p.kind] if p.kind != "other" else "", "text": p.text,
        "amount": f"₹{words.rupees(p.amount)}" if p.amount else "",
        "ends": f"{'ended' if p.ends_on < clock.today() else 'ends'} {words.day(p.ends_on)}",
        "state": STATES[p.state], "agreed": p.state in ("none", "approved"),
        "by": names.get(p.made_by, ""), "decided": names.get(p.decided_by, ""),
        "may_decide": may_decide(user, p),
    } for p in db.scalars(select(GivenPromise).where(GivenPromise.lead_id == lead_id)
                          .order_by(GivenPromise.id.desc()))]


def summary_lines(db: Session, user: User, lead_id: int) -> list[str]:
    """Added under an AI summary by code, from the register, so the model cannot change them."""
    return [f"{' '.join(x for x in (p['what'], p['amount']) if x)}{': ' if p['what'] or p['amount'] else ''}"
            f"{p['text']}, {p['ends']} ({p['state']})" for p in described(db, user, lead_id)]


def waiting(db: Session, user: User):
    return (access.visible_leads(user).join(GivenPromise, GivenPromise.lead_id == Lead.id)
            .where(GivenPromise.state == "waiting", GivenPromise.made_by != user.id))


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def act(request, lead_id, user, db, done, work):
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        try:
            work(lead)
        except workflow.Refused as refused:
            crm.record(db, "workflow.refused", actor_id=user.id, lead_id=lead.id,
                       detail=f"promise {refused.code}")
            return crm.lead_page(request, user, db, lead, 409, refused.text)
        db.commit()
        return RedirectResponse(f"/leads/{lead.id}?done={done}", status_code=303)

    @app.post("/leads/{lead_id}/promises")
    def make(request: Request, lead_id: int = Path(ge=1, le=MAX_ID), kind: str = Form(max_length=10),
             text: str = Form(max_length=400), amount: str = Form("", max_length=15),
             ends: str = Form("", max_length=10),
             user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "promise",
                   lambda lead: record(db, settings, user, lead, kind, text, amount, ends))

    @app.post("/leads/{lead_id}/promises/{number}")
    def answer(request: Request, lead_id: int = Path(ge=1, le=MAX_ID), number: int = Path(ge=1, le=MAX_ID),
               answer: str = Form(max_length=10),
               user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "decided",
                   lambda lead: decide(db, settings, user, lead, number, answer))

    @app.get("/promises")
    def to_decide(request: Request, user: User = Depends(crm.current_user),
                  db: Session = Depends(crm.get_db)):
        if user.role == "counsellor":
            crm.record(db, "promises.refused", actor_id=user.id, detail="not_permitted")
            db.commit()
            return crm.message(request, 403, "Team leads decide about promises",
                               "You can see the answer on the student's page.", user)
        if refusal := crm.limited(request, db, user, "page=promises"):
            return refusal
        rows = db.execute(waiting(db, user).order_by(None).order_by(GivenPromise.id).limit(SHOWN)
                          .with_only_columns(Lead.id, Lead.full_name, Lead.course, GivenPromise)).all()
        names = dict(db.execute(select(User.id, User.full_name)).all())
        shown = [{"id": i, "name": name, "course": course, "what": KINDS[p.kind], "text": p.text,
                  "amount": words.rupees(p.amount), "ends": words.day(p.ends_on),
                  "made": notify.when(p.made_at), "by": names.get(p.made_by, "")}
                 for i, name, course, p in rows]
        crm.record_view(request, db, "list.view", user, detail="page=promises ids="
                        + ",".join(str(i) for i in dict.fromkeys(r[0] for r in rows)))
        db.commit()
        return crm.page(request, "promises.html", user=user, promises=shown)
