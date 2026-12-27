"""Routes. Every permission check is made here, on the server."""
import logging
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, Path as PathParam, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from . import (access, audit, channel_routes, channels, clock, devices, gate, home, security,
               workflow, workflow_routes)
from .config import Settings
from .db import make_engine, make_session_factory
from .models import AuditEvent, Base, Device, Lead, LeadDetail, User
from .protect import Protector, mask_email, mask_phone
from .scrub import scrub

HERE = Path(__file__).parent
PAGE_SIZE = 25
MAX_ID = 2**63 - 1
log = logging.getLogger("educrm")

HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Not "no-referrer": that would make browsers send "Origin: null" on our forms.
    "Referrer-Policy": "same-origin",
}


class NotLoggedIn(Exception):
    pass


def _cross_site(request: Request) -> bool:
    """True if a form post came from another website (CSRF)."""
    if request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    return origin is not None and urlsplit(origin).netloc != request.headers.get("host")


def create_app(settings: Settings) -> FastAPI:
    # URLs can contain anything a user types, so request lines are not logged.
    logging.getLogger("uvicorn.access").disabled = True

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        workflow.upgrade(db)
    protector = Protector(settings.encryption_key, settings.hash_key)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters.update(scrub=scrub, ist=channels.ist)
    templates.env.globals["simulator"] = settings.simulator
    office = gate.Gate(settings, sessions)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.sessions = sessions
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request, name, status=200, **context):
        return templates.TemplateResponse(request, name, context, status_code=status)

    def message(request, status, title, text, user=None):
        return page(request, "message.html", status, title=title, text=text, user=user)

    def get_db():
        with sessions() as db:
            yield db

    def current_user(request: Request, db: Session = Depends(get_db)) -> User:
        user = security.session_user(db, settings, request.cookies.get(security.COOKIE))
        db.commit()  # also releases the database lock
        if user is None:
            raise NotLoggedIn
        channels.collect_public(db, settings, protector)  # new website messages
        return user

    def record(db, action, **fields):
        audit.append(db, settings.audit_key, action, **fields)

    # ---- errors: fixed text only, never echoing what was sent ----

    @app.middleware("http")
    async def protect(request: Request, call_next):
        try:
            # The office gate comes first: no page, file or login without it.
            reason, request.state.device_id = await run_in_threadpool(office.check, request.headers)
            if reason:
                response: Response = HTMLResponse(gate.refusal_page(reason), status_code=403)
                if request.headers.get("hx-request"):
                    response.headers["HX-Refresh"] = "true"  # show the reason full page
            elif request.method not in ("GET", "HEAD") and _cross_site(request):
                response = HTMLResponse("Request refused.", status_code=403)
            else:
                response = await call_next(request)
        except Exception as error:  # log the type only; messages may hold data
            log.error("Unhandled %s", type(error).__name__)
            response = HTMLResponse("Something went wrong.", status_code=500)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(NotLoggedIn)
    def not_logged_in(request: Request, _error):
        if request.headers.get("hx-request"):
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(RequestValidationError)
    def bad_request(request: Request, _error):
        return message(request, 400, "Bad request", "That request was not understood.")

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException):
        return message(request, error.status_code, "Not available", "This page is not available.")

    # ---- login and logout ----

    @app.get("/login")
    def login_form(request: Request):
        return page(request, "login.html", error=None)

    @app.post("/login")
    def login(request: Request, username: str = Form("", max_length=100),
              password: str = Form("", max_length=200), db: Session = Depends(get_db)):
        user = db.scalar(select(User).where(User.username == username.strip().lower()))
        if not security.check_password(user, password):
            # The typed username is not logged: it could be a phone or email.
            record(db, "login.failed", actor_id=user.id if user else None)
            db.commit()
            return page(request, "login.html", 401, error="Wrong username or password.")
        security.end_session(db, request.cookies.get(security.COOKIE))
        token = security.start_session(db, user)
        record(db, "login.success", actor_id=user.id)
        db.commit()
        response = RedirectResponse("/home", status_code=303)
        response.set_cookie(security.COOKIE, token, httponly=True, samesite="strict",
                            secure=True)
        return response

    @app.post("/logout")
    def logout(request: Request, db: Session = Depends(get_db)):
        user_id = security.end_session(db, request.cookies.get(security.COOKIE))
        if user_id is not None:
            record(db, "logout", actor_id=user_id)
        db.commit()
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(security.COOKIE)
        return response

    # ---- leads ----

    @app.get("/")
    def front():
        return RedirectResponse("/home", status_code=303)

    @app.get("/leads")
    def lead_list(request: Request, number: int = Query(1, alias="page", ge=1, le=100_000),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
        query = access.visible_leads(user)
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        pages = max(1, -(-total // PAGE_SIZE))
        # The list carries no phone or email, masked or not: those are only on
        # the detail page, which counts towards the hourly limit.
        leads = db.execute(
            query.outerjoin(LeadDetail, LeadDetail.lead_id == Lead.id)
            .with_only_columns(Lead.id, Lead.full_name, Lead.course, Lead.city, Lead.stage,
                               LeadDetail.next_on)
            .order_by(Lead.id).offset((number - 1) * PAGE_SIZE).limit(PAGE_SIZE)
        ).all()
        partial = (request.headers.get("hx-request")
                   and not request.headers.get("hx-history-restore-request"))
        seen = access.list_pages_last_hour(db, user)
        limit = settings.list_pages_per_hour
        if leads and f"page={number}" not in seen and len(seen) >= limit:
            record(db, "list.refused", actor_id=user.id, detail=f"page={number} rate_limit")
            db.commit()
            log.warning("List limit reached: user_id=%s", user.id)
            text = (f"You can open {limit} different list pages per hour. "
                    "Pages you already opened are still available.")
            if partial:
                return page(request, "_list_limit.html", 429, text=text)
            return message(request, 429, "Hourly limit reached", text, user)
        record(db, "list.view", actor_id=user.id,
               detail=f"page={number} ids={','.join(str(row.id) for row in leads)}")
        db.commit()
        return page(request, "_lead_table.html" if partial else "leads.html",
                    user=user, leads=leads, number=number, pages=pages, total=total,
                    today=clock.today())

    def open_lead(request, lead_id, user, db):
        """Permission and hourly limit for one lead: (lead, None) or (None, refusal page).
        Used by every route about a lead, so sending counts like viewing."""
        lead = db.scalar(access.visible_leads(user).where(Lead.id == lead_id))
        if lead is None:
            # Record the ID only if it is a real lead. A made-up number typed
            # into the URL could be somebody's phone number.
            exists = db.scalar(select(Lead.id).where(Lead.id == lead_id)) is not None
            record(db, "lead.refused", actor_id=user.id, lead_id=lead_id if exists else None,
                   detail="not_permitted" if exists else "not_found")
            db.commit()
            # Same answer for both, so nobody can probe which IDs exist.
            return None, message(request, 404, "Not available", "This lead is not available.", user)

        seen = access.viewed_last_hour(db, user)
        limit = settings.view_limit_per_hour
        if lead.id not in seen and len(seen) >= limit:
            record(db, "lead.refused", actor_id=user.id, lead_id=lead.id, detail="rate_limit")
            db.commit()
            log.warning("View limit reached: user_id=%s lead_id=%s", user.id, lead.id)
            return None, message(request, 429, "Hourly limit reached",
                                 f"You can open {limit} different leads per hour. "
                                 "Leads you already opened are still available.", user)
        record(db, "lead.view", actor_id=user.id, lead_id=lead.id)
        return lead, None

    def lead_page(request, user, db, lead, status=200, error=None):
        phone, email = protector.decrypt(lead.phone_enc), protector.decrypt(lead.email_enc)
        view = {
            "id": lead.id, "name": lead.full_name, "course": lead.course,
            "city": lead.city, "stage": lead.stage, "owner": lead.owner.full_name,
            "created": lead.created_at.strftime("%d %b %Y"),
            "phone": mask_phone(phone) if phone else "not given",
            "email": mask_email(email) if email else "not given",
        }
        row = workflow.details(db, lead.id)
        context = {
            "user": user, "lead": view, "error": error, "today": clock.today(),
            "next_on": row.next_on, "age": workflow.age_now(row),
            "held": workflow.held_for_guardian(db, lead.id),
            "consents": workflow.consent_history(db, lead.id), "way": workflow.way,
            "consent_kinds": workflow.CONSENTS, "stages": workflow.STAGES,
            "outcomes": workflow.OUTCOMES if workflow.open_call(db, lead) else None,
            "counsellors": [(c.id, c.full_name) for c in workflow.counsellors(db, user)],
            "owner_id": lead.owner_id,
            "timeline": channels.timeline(db, lead),
            "flag": channels.flag_of(db, lead.id), "opt_out": channels.opt_out_of(db, lead.id),
            "window_ends": channels.whatsapp_window_ends(db, lead),
            "adapters": channels.ADAPTERS, "templates": channels.TEMPLATES,
            "used": len(access.viewed_last_hour(db, user)),
            "limit": settings.view_limit_per_hour,
        }
        db.commit()
        return page(request, "lead_detail.html", status, **context)

    @app.get("/leads/{lead_id}")
    def lead_detail(request: Request, lead_id: int = PathParam(ge=1, le=MAX_ID),
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
        lead, refusal = open_lead(request, lead_id, user, db)
        return refusal or lead_page(request, user, db, lead)

    # ---- audit log (manager only) ----

    @app.get("/audit")
    def audit_log(request: Request, number: int = Query(1, alias="page", ge=1, le=100_000),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            record(db, "audit.refused", actor_id=user.id, detail="not_permitted")
            db.commit()
            return message(request, 403, "Not allowed", "Only the manager can read the audit log.", user)
        ok, _count, _head, chain = audit.verify(db, settings.audit_key)
        total = db.scalar(select(func.count(AuditEvent.id)))
        rows = db.execute(
            select(AuditEvent, User.username)
            .outerjoin(User, User.id == AuditEvent.actor_id)
            .order_by(AuditEvent.id.desc()).offset((number - 1) * 50).limit(50)
        ).all()
        db.commit()
        return page(request, "audit.html", user=user, rows=rows, ok=ok, chain=chain,
                    number=number, pages=max(1, -(-total // 50)))

    # ---- office devices (manager only) ----

    def not_manager(request, user, db):
        record(db, "devices.refused", actor_id=user.id, detail="not_permitted")
        db.commit()
        return message(request, 403, "Not allowed", "Only the manager can manage devices.", user)

    @app.get("/devices")
    def device_list(request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        rows = db.scalars(select(Device).order_by(Device.id)).all()
        db.commit()
        return page(request, "devices.html", user=user, devices=rows,
                    current=request.state.device_id)

    @app.post("/devices/{device_id}/revoke")
    def device_revoke(request: Request, device_id: int = PathParam(ge=1, le=MAX_ID),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        device = db.get(Device, device_id)
        if device is None:
            db.commit()
            return message(request, 404, "Not available", "That device is not registered.", user)
        devices.set_status(db, settings.audit_key, device, "revoked", actor_id=user.id)
        db.commit()
        return RedirectResponse("/devices", status_code=303)

    crm = SimpleNamespace(
        settings=settings, protector=protector, get_db=get_db, current_user=current_user,
        record=record, page=page, message=message, open_lead=open_lead, lead_page=lead_page)
    for routes in (home, channel_routes, workflow_routes):
        routes.add(app, crm)
    return app
