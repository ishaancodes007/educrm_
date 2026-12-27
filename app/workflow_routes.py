"""Buttons on the lead page: stage, call outcome, age, consent, reassignment."""
from datetime import date

from fastapi import Depends, FastAPI, Form, Path, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from . import channels, workflow
from .models import User

MAX_ID = 2**63 - 1


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def act(request, lead_id, user, db, what, work, back=None):
        """Permission and limit, then the action, then back to the page."""
        lead, refusal = crm.open_lead(request, lead_id, user, db)
        if refusal:
            return refusal
        try:
            work(lead)
        except workflow.Refused as refused:
            crm.record(db, "workflow.refused", actor_id=user.id, lead_id=lead.id,
                       detail=f"{what} {refused.code}")
            return crm.lead_page(request, user, db, lead, 409, refused.text)
        db.commit()
        return RedirectResponse(back or f"/leads/{lead.id}?done={what}", status_code=303)

    def chosen_date(text):
        try:
            return date.fromisoformat(text) if text else None
        except ValueError:
            raise workflow.Refused("bad_date", "That is not a date.")

    @app.post("/leads/{lead_id}/outcome")
    def outcome(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
                outcome: str = Form(max_length=20), note: str = Form("", max_length=2000),
                stage: str = Form("", max_length=20), next_on: str = Form("", max_length=10),
                user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "outcome",
                   lambda lead: workflow.call_outcome(db, settings, user, lead, outcome,
                                                      note, stage, chosen_date(next_on)))

    @app.post("/leads/{lead_id}/stage")
    def stage(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
              stage: str = Form(max_length=20), next_on: str = Form("", max_length=10),
              user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "stage",
                   lambda lead: workflow.set_stage(db, settings, user, lead, stage,
                                                   chosen_date(next_on)))

    @app.post("/leads/{lead_id}/age")
    def age(request: Request, lead_id: int = Path(ge=1, le=MAX_ID), age: int = Form(ge=0, le=999),
            user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "age",
                   lambda lead: workflow.set_age(db, settings, lead.id, age, user))

    @app.post("/leads/{lead_id}/consent")
    def consent(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
                kind: str = Form(max_length=20), how: str = Form("", max_length=20),
                withdraw: bool = Form(False),
                user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        def work(lead):
            if kind not in workflow.CONSENTS:
                raise workflow.Refused("bad_consent", "Choose a consent from the list.")
            if withdraw and kind == "contact":
                channels.opt_out(db, settings, lead.id, "staff", user.id)
            elif withdraw:
                workflow.record_consent(db, settings, lead.id, kind, False, "staff", user.id)
            elif how not in workflow.CONSENTS[kind][1]:
                raise workflow.Refused("bad_consent", "Say how the consent was given.")
            elif kind == "contact" and channels.opt_out_of(db, lead.id):
                raise workflow.Refused("opted_out", "The student opted out. "
                                       "Only the student can undo that, by writing START.")
            else:
                workflow.record_consent(db, settings, lead.id, kind, True, how, user.id)
        return act(request, lead_id, user, db, "consent", work)

    @app.post("/leads/{lead_id}/reassign")
    def reassign(request: Request, lead_id: int = Path(ge=1, le=MAX_ID),
                 owner_id: int = Form(ge=1, le=MAX_ID), from_home: bool = Form(False),
                 user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        return act(request, lead_id, user, db, "reassign",
                   lambda lead: workflow.reassign(db, settings, user, lead, owner_id),
                   back="/home" if from_home else None)
