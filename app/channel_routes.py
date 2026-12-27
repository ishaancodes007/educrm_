"""Pages for contacting a lead, the review queue and the simulator."""
from fastapi import Depends, FastAPI, Form, Path, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import access, channels, mail, workflow
from .models import Lead, User
from .protect import mask_email, mask_phone
from .scrub import scrub

MAX_ID = 2**63 - 1
SIMULATED = ("whatsapp", "sms", "email", "call", "video")
REVIEW_REASONS = {"new_contact": "New contact", "several": "Matches several students",
                  "conflict": "Phone and email disagree"}


def add(app: FastAPI, crm) -> None:
    settings, protector = crm.settings, crm.protector

    def refuse(request, db, user, lead, refused: channels.Refused, what: str,
               draft=None):
        crm.record(db, "channel.refused", actor_id=user.id, lead_id=lead.id,
                   detail=f"{what} {refused.code}")
        return crm.lead_page(request, user, db, lead, 409, refused.text, draft=draft)

    # ---- contact a lead, always by lead ID ----

    @app.post("/leads/{lead_id}/contact")
    def contact(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
                channel: str = Form(max_length=20), text: str = Form("", max_length=2000),
                template: str = Form("", max_length=30),
                user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        try:
            item = channels.send(db, settings, protector, user, lead, channel, text, template)
        except channels.Refused as refused:
            # Only a known channel name is logged, never what was typed.
            known = channel if channel in channels.ADAPTERS else "unknown"
            return refuse(request, db, user, lead, refused, known, (known, scrub(text)))
        db.commit()
        done = "queued" if item.status == "sending" else channel
        return RedirectResponse(f"/leads/{lead.id}?done={done}", status_code=303)

    @app.post("/leads/{lead_id}/retry/{interaction_id}")
    def retry(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
              interaction_id: int = Path(ge=1, le=MAX_ID),
              user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        try:
            mail.retry(db, settings, protector, user, lead, interaction_id)
        except channels.Refused as refused:
            return refuse(request, db, user, lead, refused, "email")
        db.commit()
        return RedirectResponse(f"/leads/{lead.id}?done=queued", status_code=303)

    @app.post("/leads/{lead_id}/visit")
    def visit(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
              text: str = Form("", max_length=2000),
              user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        channels.log_visit(db, settings, user, lead, text)
        db.commit()
        return RedirectResponse(f"/leads/{lead.id}?done=walkin", status_code=303)

    @app.post("/leads/{lead_id}/optout")
    def optout(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
               user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        channels.opt_out(db, settings, lead.id, "staff", user.id)
        db.commit()
        return RedirectResponse(f"/leads/{lead.id}", status_code=303)

    @app.post("/leads/{lead_id}/keep-contact")
    def keep_contact(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
                     user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        """The counsellor read the flagged message: it was not a request to stop."""
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        if channels.clear_flag(db, lead.id):
            crm.record(db, "optout.unflagged", actor_id=user.id, lead_id=lead.id)
        db.commit()
        return RedirectResponse(f"/leads/{lead.id}", status_code=303)

    # ---- review queue: team leads and the manager ----

    def not_reviewer(request, db, user):
        crm.record(db, "review.refused", actor_id=user.id, detail="not_permitted")
        db.commit()
        return crm.message(request, 403, "Not allowed", "Team leads and the manager sort unclear messages. Ask your team lead.", user)

    def visible(db, user, lead_id):
        return db.scalar(access.visible_leads(user).where(Lead.id == lead_id))

    def review_page(request, db, user, status=200, error=None):
        items = access.open_reviews(db, user)
        rows = []
        for item in items[:20]:
            phone, email = protector.decrypt(item.phone_enc), protector.decrypt(item.email_enc)
            wanted = access.candidate_ids(item)
            leads = db.scalars(access.visible_leads(user).where(Lead.id.in_(wanted))
                               .order_by(Lead.id)).all()
            rows.append({
                "id": item.id, "reason": REVIEW_REASONS[item.reason], "body": item.body,
                "channel": channels.ADAPTERS[item.channel].label, "simulated": item.simulated,
                "name": item.name, "course": item.course, "created_at": item.created_at,
                "phone": mask_phone(phone) if phone else "", "stop": item.wants_stop,
                "email": mask_email(email) if email else "",
                "leads": [(x.id, x.full_name) for x in leads], "hidden": len(wanted) - len(leads),
            })
        people = [(c.id, c.full_name) for c in workflow.counsellors(db, user)]
        crm.record(db, "review.view", actor_id=user.id,
                   detail=f"reviews={','.join(str(r['id']) for r in rows)}")
        db.commit()
        return crm.page(request, "review.html", status, user=user, items=rows, total=len(items),
                        counsellors=people, error=error)

    @app.get("/review")
    def review(request: Request, user: User = Depends(crm.current_user),
               db: Session = Depends(crm.get_db)):
        if not access.can_review(user):
            return not_reviewer(request, db, user)
        return review_page(request, db, user)

    @app.post("/review/{item_id}")
    def decide(request: Request, item_id: int = Path(ge=1, le=MAX_ID),
               action: str = Form(max_length=20), lead_id: int = Form(0, ge=0, le=MAX_ID),
               other_id: int = Form(0, ge=0, le=MAX_ID), owner_id: int = Form(0, ge=0, le=MAX_ID),
               user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if not access.can_review(user):
            return not_reviewer(request, db, user)
        # Looked up through the same filter as the page, so IDs cannot be guessed.
        item = next((i for i in access.open_reviews(db, user) if i.id == item_id), None)
        if item is None:
            return review_page(request, db, user, 404, "Someone has already dealt with that message.")
        lead = visible(db, user, lead_id)
        error = None
        if action == "attach" and lead:
            channels.attach(db, settings, protector, item, lead, user)
        elif action == "merge" and lead:
            other = visible(db, user, other_id)
            if other is None or not {lead.id, other.id} <= access.candidate_ids(item):
                error = "Choose two of the students listed for this message."
            else:
                try:
                    channels.merge(db, settings, protector, lead, other, confirmed_by=user)
                    channels.attach(db, settings, protector, item, lead, user)
                except channels.Refused as refused:
                    error = refused.text
        elif action == "new":
            if owner_id:
                owner = next((c for c in workflow.counsellors(db, user) if c.id == owner_id), None)
            else:  # automatic: fewest open leads, within the team lead's own team
                owner = workflow.least_busy(db, user.team_id)
            if owner is None:
                error = "Choose a counsellor."
            else:
                channels.create_lead(db, settings, protector, item, owner, user)
        elif action == "dismiss":
            item.status = "done"
            crm.record(db, "review.dismissed", actor_id=user.id, detail=f"review={item.id}")
        else:
            error = "Choose one of your team's students."
        if error:
            return review_page(request, db, user, 409, error)
        db.commit()
        return RedirectResponse("/review", status_code=303)

    # ---- walk-ins at the front desk ----

    @app.get("/walkin")
    def walkin_form(request: Request, saved: bool = False,
                    user: User = Depends(crm.current_user)):
        return crm.page(request, "walkin.html", user=user, courses=settings.courses, saved=saved)

    @app.post("/walkin")
    def walkin(request: Request, name: str = Form("", max_length=100),
               phone: str = Form("", max_length=30), email: str = Form("", max_length=200),
               age: str = Form("", max_length=3), course: str = Form("", max_length=80),
               city: str = Form("", max_length=50), text: str = Form("", max_length=2000),
               consent: bool = Form(False), user: User = Depends(crm.current_user),
               db: Session = Depends(crm.get_db)):
        error = None
        if age and not (age.isdecimal() and 10 <= int(age) <= 99):
            error = "Give an age between 10 and 99, or leave it empty."
        elif not name.strip():
            error = "Write the student's name."
        else:
            try:
                channels.receive(db, settings, protector, "walkin", phone=phone, email=email,
                                 text=text, name=name, city=city, age=int(age) if age else None,
                                 course=course if course in settings.courses else "", consent=consent,
                                 actor_id=user.id)
            except channels.Refused as refused:
                error = refused.text
        db.commit()
        if error:
            return crm.page(request, "walkin.html", 400, user=user, courses=settings.courses,
                            error=f"{error} Nothing was saved.")
        # The same answer whoever it matched, as on the public site.
        return RedirectResponse("/walkin?saved=true", status_code=303)

    # ---- simulator: plays the student's side ----

    if not settings.simulator:
        return

    def simulator_page(request, user, status=200, error=None, done=False, lead_id=None):
        return crm.page(request, "simulator.html", status, user=user, error=error, done=done,
                        lead_id=lead_id, public_port=settings.public_port,
                        choices=[(c, channels.ADAPTERS[c].label) for c in SIMULATED])

    @app.get("/simulator")
    def simulator(request: Request, user: User = Depends(crm.current_user)):
        return simulator_page(request, user)

    @app.post("/simulator")
    def simulate(request: Request, channel: str = Form(max_length=20),
                 lead_id: str = Form("", max_length=12), sender: str = Form("", max_length=200),
                 text: str = Form("", max_length=2000),
                 user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if channel not in SIMULATED:
            return simulator_page(request, user, 400, "Choose a channel.")
        by_email = channels.ADAPTERS[channel].address == "email"
        chosen = None
        if lead_id.strip():
            # The server fills in the student's own number; it is not shown.
            if lead_id.strip().isdecimal():
                chosen, refusal = crm.open_lead(request, int(lead_id), user, db)
                if refusal:
                    return refusal
            else:
                return simulator_page(request, user, 400, "The student ID must be a number.")
            sender = protector.decrypt(chosen.email_enc if by_email else chosen.phone_enc)
        try:
            channels.receive(db, settings, protector, channel, text=text, simulated=True,
                             actor_id=user.id, **{"email" if by_email else "phone": sender})
        except channels.Refused as refused:
            db.commit()
            return simulator_page(request, user, 400, refused.text)
        db.commit()
        # For a typed number we do not say what it matched.
        return simulator_page(request, user, done=True, lead_id=chosen.id if chosen else None)
