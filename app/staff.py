"""Staff accounts: the manager adds people and chooses each person's role.

A new or reset account gets a one-time password that must be changed at the
first sign-in. Accounts are switched off, never deleted, so the log stays true.
"""
import re
import secrets

from fastapi import Depends, FastAPI, Form, Path, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import audit, lockout, notify, security, workflow
from .models import ROLES, Lead, StaffState, Team, User, UserSession
from .scrub import scrub
from .workflow import Refused

MAX_ID = 2**63 - 1
MIN_PASSWORD = 12
ROLE_NAMES = {"counsellor": "Counsellor", "team_lead": "Team lead", "manager": "Manager"}


def state_of(db: Session, user: User) -> StaffState:
    """Accounts from before this table existed are active, with no change due."""
    row = db.get(StaffState, user.id)
    if row is None:
        row = StaffState(user_id=user.id, active=True, must_change=False)
        db.add(row)
        db.flush()
    return row


def find_team(db: Session, name: str) -> Team:
    name = scrub(name, 50).strip()
    if not name:
        raise Refused("no_team", "Choose a team, or type a name for a new one.")
    team = db.scalar(select(Team).where(func.lower(Team.name) == name.lower()))
    if team is None:
        team = Team(name=name)
        db.add(team)
        db.flush()
    return team


def create(db: Session, settings, full_name, username, role, team_name="", password=None,
           actor_id=None) -> tuple[User, str]:
    """Add a person. Without a password, a one-time one is made and returned."""
    full_name, username = scrub(full_name, 100).strip(), username.strip().lower()
    if not full_name:
        raise Refused("no_name", "Type the person's name.")
    if not re.fullmatch(r"[a-z][a-z0-9._-]{2,29}", username) or re.search(r"\d{8}", username):
        raise Refused("bad_username", "A username has 3 to 30 small letters, digits, dots or "
                                      "hyphens, and starts with a letter. No phone numbers.")
    if db.scalar(select(User.id).where(User.username == username)):
        raise Refused("username_taken", "Someone already has that username.")
    if role not in ROLES:
        raise Refused("bad_role", "Choose a role from the list.")
    team = None if role == "manager" else find_team(db, team_name)
    one_time = password is None
    password = password or secrets.token_urlsafe(12)
    user = User(username=username, full_name=full_name, role=role, team_id=team.id if team else None,
                password_hash=security.hash_password(password))
    db.add(user)
    db.flush()
    db.add(StaffState(user_id=user.id, active=True, must_change=one_time))
    audit.append(db, settings.audit_key, "staff.added", actor_id=actor_id,
                 detail=f"user={user.id} role={role}")
    return user, password


def reset_password(db: Session, settings, user: User, actor_id) -> str:
    password = secrets.token_urlsafe(12)
    user.password_hash = security.hash_password(password)
    state_of(db, user).must_change = True
    lockout.clear_name(db, settings, user.username)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.append(db, settings.audit_key, "staff.password_reset", actor_id=actor_id,
                 detail=f"user={user.id}")
    return password


def switch_off(db: Session, settings, user: User, actor: User) -> int:
    """Sign the person out for good and share their students in the same team."""
    state_of(db, user).active = False
    db.flush()  # so the sharing below skips them
    moved = {}
    leads = db.scalars(select(Lead).where(Lead.owner_id == user.id).order_by(Lead.id)).all()
    for lead in leads:
        owner = workflow.least_busy(db, user.team_id)
        if owner is None:
            raise Refused("no_counsellor", "Nobody else in the team can take over these "
                                           "students. Add another counsellor to it first.")
        workflow.reassign(db, settings, actor, lead, owner.id, tell=False)
        moved[owner.id] = moved.get(owner.id, 0) + 1
        db.flush()
    for owner_id, count in moved.items():  # one line, not one for each student
        notify.tell(db, owner_id, "moved", extra=str(count))
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.append(db, settings.audit_key, "staff.switched_off", actor_id=actor.id,
                 detail=f"user={user.id}")
    return len(leads)


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def not_manager(request, user, db):
        crm.record(db, "staff.refused", actor_id=user.id, detail="not_permitted")
        db.commit()
        return crm.message(request, 403, "Only the manager opens this page",
                           "Ask your manager to add a person or reset a password.", user)

    def staff_page(request, user, db, status=200, **extra):
        open_leads = dict(db.execute(select(Lead.owner_id, func.count()).where(
            Lead.stage.in_(workflow.OPEN)).group_by(Lead.owner_id)).all())
        people = [(p, state_of(db, p), open_leads.get(p.id, 0))
                  for p in db.scalars(select(User).order_by(User.id))]
        people.sort(key=lambda row: not row[1].active)
        locked = lockout.locks(db, settings, people=[p for p, *_rest in people])[0]
        teams = list(db.scalars(select(Team.name).order_by(Team.name)))
        context = {"error": None, "issued": None, "done": "", "typed": {}} | extra
        db.commit()
        return crm.page(request, "staff.html", status, user=user, people=people, teams=teams,
                        locked=locked,
                        roles=ROLE_NAMES, **context)

    @app.get("/staff")
    def staff_list(request: Request, user: User = Depends(crm.current_user),
                   db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        return staff_page(request, user, db)

    @app.post("/staff")
    def staff_add(request: Request, full_name: str = Form("", max_length=100),
                  username: str = Form("", max_length=100), role: str = Form("", max_length=20),
                  team: str = Form("", max_length=50),
                  user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        try:
            person, password = create(db, settings, full_name, username, role, team,
                                      actor_id=user.id)
        except Refused as refused:
            db.rollback()
            return staff_page(request, user, db, 409, error=refused.text,
                              typed={"full_name": scrub(full_name), "username": scrub(username),
                                     "role": role, "team": scrub(team)})
        return staff_page(request, user, db, issued=(person, password))

    @app.post("/staff/{person_id}")
    def staff_change(request: Request, person_id: int = Path(ge=1, le=MAX_ID),
                     action: str = Form(max_length=20),
                     user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        person = db.get(User, person_id)
        if person is None or person.id == user.id:
            return staff_page(request, user, db, 409, error="Choose another person from the list. "
                              "Your own password is under your name at the top.")
        active = state_of(db, person).active
        try:
            if action == "reset" and active:
                password = reset_password(db, settings, person, user.id)
                return staff_page(request, user, db, issued=(person, password))
            if action == "lift_lock":
                lockout.clear_name(db, settings, person.username)
                crm.record(db, "login.lock_lifted", actor_id=user.id, detail=f"user={person.id}")
                return staff_page(request, user, db, done=f"{person.full_name} can sign in again.")
            if action == "off" and active:
                moved = switch_off(db, settings, person, user)
                done = f"{person.full_name} can no longer sign in."
                if moved:
                    done += f" {moved} student{'' if moved == 1 else 's'} moved to the rest of the team."
                return staff_page(request, user, db, done=done)
            if action == "on" and not active:
                state_of(db, person).active = True
                crm.record(db, "staff.switched_on", actor_id=user.id, detail=f"user={person.id}")
                password = reset_password(db, settings, person, user.id)
                return staff_page(request, user, db, issued=(person, password))
            raise Refused("bad_action", "That was already done.")
        except Refused as refused:
            db.rollback()
            return staff_page(request, user, db, 409, error=refused.text)

    # ---- everyone's own password ----

    def password_page(request, user, db, status=200, error=None):
        forced = state_of(db, user).must_change
        db.commit()
        return crm.page(request, "password.html", status, user=user, error=error, forced=forced,
                        least=MIN_PASSWORD, done=request.query_params.get("done") == "1")

    @app.get("/password")
    def password_form(request: Request, user: User = Depends(crm.current_user),
                      db: Session = Depends(crm.get_db)):
        return password_page(request, user, db)

    @app.post("/password")
    def password_change(request: Request, current: str = Form("", max_length=200),
                        new: str = Form("", max_length=200), again: str = Form("", max_length=200),
                        user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        error, device_id = None, request.state.device_id
        right = security.check_password(user, current)
        if lockout.locked_until(db, settings, user.username, device_id):
            error = f"Too many wrong passwords. Try again in {settings.login_lock_minutes} minutes."
        elif not right:
            crm.record(db, "login.failed", actor_id=user.id)
            lockout.failed(db, settings, user.username, device_id, user)
            error = "The current password is wrong."
        elif new != again:
            error = "The two new passwords are different."
        elif len(new) < MIN_PASSWORD:
            error = f"Use at least {MIN_PASSWORD} characters. A few words in a row work well."
        elif new == current or user.username in new.lower():
            error = "Choose a password that is new and does not contain your username."
        if error:
            return password_page(request, user, db, 400, error)
        user.password_hash = security.hash_password(new)
        state_of(db, user).must_change = False
        # Any other computer still signed in with the old password is signed out.
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        token = security.start_session(db, user)
        crm.record(db, "password.changed", actor_id=user.id)
        db.commit()
        response = RedirectResponse("/password?done=1", status_code=303)
        response.set_cookie(security.COOKIE, token, httponly=True, samesite="strict", secure=True)
        return response
