"""Routes. Every permission check is made here, on the server."""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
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

from . import (access, audit, channel_routes, channels, clock, devices, gate, gate_page, home,
               ai, automatic, costs, given, lockout, mail, notify, security, sheet, staff, student_page, today, trace, watch, words, workflow, workflow_routes)
from .config import Settings
from .db import make_engine, make_session_factory
from .models import AuditEvent, Base, Device, Lead, LeadDetail, SystemState, User
from .protect import Protector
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


# What the security page says about each kind of refused or failed attempt.
DENIED = {
    "gate.refused": "Computer blocked at the door", "login.failed": "Sign-in failed",
    "login.locked": "Sign-in locked", "login.refused": "Sign-in refused while locked",
    "lead.refused": "Student record refused", "list.refused": "Student list refused",
    "audit.refused": "Audit log refused", "devices.refused": "Security page refused",
    "review.refused": "Review queue refused", "channel.refused": "Contact refused",
    "workflow.refused": "Change refused", "staff.refused": "Staff page refused", "automatic.refused": "Automatic messages refused",
    "courses.refused": "Course sheet refused", "costs.refused": "Cost calculator refused",
    "promises.refused": "Promises refused",
}
CODES = {
    "no_gateway": "It did not come through the office address", "ip_not_allowed": "Outside the office network",
    "no_certificate": "No device certificate", "unknown_device": "Device not registered",
    "revoked_device": "Device revoked", "rate_limit": "Hourly limit reached", "username": "Too many wrong passwords",
    "not_permitted": "Not allowed for this person", "not_found": "No such record",
    "opted_out": "The student has opted out", "guardian_consent": "Under 18, no guardian consent",
    "outside_24h": "WhatsApp window closed",
}


class NotLoggedIn(Exception):
    """`go` is the page to send the person to."""
    def __init__(self, go="/login"):
        self.go = go


def _cross_site(request: Request) -> bool:
    """True if a form post came from another website (CSRF)."""
    if request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    return origin is not None and urlsplit(origin).netloc != request.headers.get("host")


def create_app(settings: Settings) -> FastAPI:
    ai.check_settings(settings)
    # URLs can contain anything a user types, so request lines are not logged.
    logging.getLogger("uvicorn.access").disabled = True

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        workflow.upgrade(db)
        courses, demo = sheet.read(db, settings), db.get(SystemState, "demo_data") is not None
        db.commit()
    sheet.export(settings, courses, demo)
    protector = Protector(settings.encryption_key, settings.hash_key)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters.update(scrub=scrub, when=words.when, day=words.day,
                                 first_name=words.first_name)
    templates.env.globals["simulator"] = settings.simulator
    office = gate.Gate(settings, sessions)

    postman = mail.Worker(sessions, settings, protector) if settings.email_on else None
    minute = automatic.Worker(sessions, settings, protector)

    @asynccontextmanager
    async def background(_app):
        """Runs with the real server only; tests call the workers' functions themselves."""
        if postman:
            postman.start()
        minute.start()
        yield
        minute.stop()
        if postman:
            postman.stop()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=background)
    app.state.settings = settings
    app.state.sessions = sessions
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def login_page(request, status=200, error=None):
        return page(request, "login.html", status, error=error)

    def page(request, name, status=200, **context):
        event = getattr(request.state, "mark", None)
        context |= {"device": getattr(request.state, "device_name", ""),
                    "mark": event and {"code": trace.code(settings.audit_key, event.id),
                                       "when": words.when(datetime.fromisoformat(event.ts))},
                    "path": request.url.path, "unread": getattr(request.state, "unread", 0), "office": settings.office_name}
        return templates.TemplateResponse(request, name, context, status_code=status)

    def message(request, status, title, text, user=None):
        return page(request, "message.html", status, title=title, text=text, user=user)

    def get_db():
        with sessions() as db:
            yield db

    def signed_in(request, db, active) -> User:
        user = security.session_user(db, settings, request.cookies.get(security.COOKIE), active)
        db.commit()  # also releases the database lock
        if user is None:
            raise NotLoggedIn
        if request.url.path != "/password" and security.must_change_password(db, user.id):
            db.commit()
            raise NotLoggedIn("/password")
        channels.collect_public(db, settings, protector)  # new website messages
        request.state.unread = notify.unread(db, user)
        db.commit()
        return user

    def current_user(request: Request, db: Session = Depends(get_db)) -> User:
        return signed_in(request, db, active=True)

    def polling_user(request: Request, db: Session = Depends(get_db)) -> User:
        """For a screen that refreshes itself: the idle timeout keeps running."""
        return signed_in(request, db, active=False)

    def record(db, action, **fields):
        audit.append(db, settings.audit_key, action, **fields)

    def is_demo(db) -> bool:
        return db.get(SystemState, "demo_data") is not None

    def record_view(request, db, action, user, lead_id=None, detail=""):
        """Log what is about to be shown, and mark the page with this event's code."""
        request.state.mark = audit.append(
            db, settings.audit_key, action, actor_id=user.id, lead_id=lead_id,
            detail=f"{detail.partition(' ')[0]} device={request.state.device_id} "
                   f"{detail.partition(' ')[2]}".strip())

    # ---- errors: fixed text only, never echoing what was sent ----

    @app.middleware("http")
    async def protect(request: Request, call_next):
        reason = None
        try:
            # The office gate comes first: no page, file or login without it.
            reason, request.state.device_id, request.state.device_name, reference = \
                await run_in_threadpool(office.check, request.headers)
            if reason:
                response: Response = HTMLResponse(gate.refusal_page(reason, reference), status_code=403)
                if request.headers.get("hx-request"):
                    response.headers["HX-Refresh"] = "true"  # show the reason full page
            elif request.method not in ("GET", "HEAD") and _cross_site(request):
                response = HTMLResponse("Request refused.", status_code=403)
            else:
                response = await call_next(request)
        except Exception as error:  # log the type only; messages may hold data
            log.error("Unhandled %s", type(error).__name__)
            response = HTMLResponse(
                "EduCRM could not finish this, and nothing was saved. Go back and try again. "
                "If it happens twice, tell your manager.", status_code=500)
        response.headers.update(HEADERS)
        if reason:
            response.headers["Content-Security-Policy"] = gate_page.POLICY
        return response

    @app.exception_handler(NotLoggedIn)
    def not_logged_in(request: Request, error: NotLoggedIn):
        if request.headers.get("hx-request"):
            return Response(status_code=401, headers={"HX-Redirect": error.go})
        return RedirectResponse(error.go, status_code=303)

    @app.exception_handler(RequestValidationError)
    def bad_request(request: Request, _error):
        return message(request, 400, "That was not understood",
                       "Nothing was saved. Go back, check what you typed and try again.")

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException):
        return message(request, error.status_code, "No page here",
                       "Check the address, or start again from the top menu.")

    # ---- login and logout ----

    @app.get("/login")
    def login_form(request: Request):
        return login_page(request)

    @app.post("/login")
    def login(request: Request, username: str = Form("", max_length=100),
              password: str = Form("", max_length=200), db: Session = Depends(get_db)):
        user = db.scalar(select(User).where(User.username == username.strip().lower()))
        device_id = request.state.device_id
        until = lockout.locked_until(db, settings, username, device_id)
        # Checked even while locked, so that every answer takes about as long.
        right = security.check_password(user, password)
        if until:
            record(db, "login.refused", actor_id=user.id if user else None)
        elif not right or security.switched_off(db, user.id):
            # The typed username is not logged: it could be a phone or email.
            record(db, "login.failed", actor_id=user.id if user else None)
            lockout.failed(db, settings, username, device_id, user)
            until = lockout.locked_until(db, settings, username, device_id)
        if until:
            db.commit()
            return login_page(request, 429, "Too many wrong passwords. Try again after "
                              f"{words.at(until + timedelta(minutes=1))}, or ask your manager.")
        if not right or security.switched_off(db, user.id):
            db.commit()
            return login_page(request, 401, "Wrong username or password.")
        lockout.clear_name(db, settings, username)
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

    def list_rows(db, query):
        # No phone or email here, masked or not: those are only on the student
        # page, which counts towards the hourly limit.
        return db.execute(
            query.outerjoin(LeadDetail, LeadDetail.lead_id == Lead.id)
            .join(User, User.id == Lead.owner_id)
            .with_only_columns(Lead.id, Lead.full_name, Lead.course, Lead.city, Lead.stage,
                               User.full_name.label("owner"), LeadDetail.next_on)).all()

    @app.get("/leads")
    def lead_list(request: Request, number: int = Query(1, alias="page", ge=1, le=100_000),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
        query = access.visible_leads(user)
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        pages = max(1, -(-total // PAGE_SIZE))
        leads = list_rows(db, query.order_by(Lead.id).offset((number - 1) * PAGE_SIZE)
                          .limit(PAGE_SIZE))
        partial = (request.headers.get("hx-request")
                   and not request.headers.get("hx-history-restore-request"))
        seen = access.list_pages_last_hour(db, user)
        limit = settings.list_pages_per_hour
        if leads and f"page={number}" not in seen and len(seen) >= limit:
            record(db, "list.refused", actor_id=user.id, detail=f"page={number} rate_limit")
            db.commit()
            log.warning("List limit reached: user_id=%s", user.id)
            text = (f"You can open {limit} different list pages per hour. "
                    "Pages you already opened are still available. This keeps the list "
                    "from being copied out.")
            if partial:
                return page(request, "_list_limit.html", 429, text=text)
            return message(request, 429, "Hourly limit reached", text, user)
        record_view(request, db, "list.view", user,
                    detail=f"page={number} ids={','.join(str(row.id) for row in leads)}")
        db.commit()
        return page(request, "_lead_table.html" if partial else "leads.html",
                    user=user, leads=leads, number=number, pages=pages, total=total,
                    today=clock.today())

    def open_lead(request, lead_id, user, db, queue=None):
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
            return None, message(request, 404, "This student is not on your list",
                                 "You can open only the students you are responsible for. "
                                 "Your team lead can reassign one to you.", user)

        seen = access.viewed_last_hour(db, user)
        limit = settings.view_limit_per_hour
        if lead.id not in seen and len(seen) >= limit:
            record(db, "lead.refused", actor_id=user.id, lead_id=lead.id, detail="rate_limit")
            db.commit()
            log.warning("View limit reached: user_id=%s lead_id=%s", user.id, lead.id)
            text = (f"You can open {limit} different students per hour. Students you already "
                    "opened are still available. Ask your team lead if you need more.")
            if queue:  # the first in the queue was to open by itself
                return None, page(request, "today_empty.html", 429, user=user, queue=queue,
                                  limit_text=text)
            return None, message(request, 429, "Hourly limit reached", text, user)
        record_view(request, db, "lead.view", user, lead.id)
        notify.opened(db, user, lead.id)
        db.flush()
        request.state.unread = notify.unread(db, user)
        return lead, None

    def queue_of(db, user, seen=None):
        """A counsellor's students due up to today."""
        return today.queue(db, settings, user, clock.today() + timedelta(days=1), seen)

    def student_context(db, user, lead, after=None):
        student = student_page.build(db, settings, protector, lead, user)
        return {
            "user": user, "s": student, "today": clock.today(),
            "timeline": student_page.timeline(db, lead, student["first"], after),
            "counsellors": [(c.id, c.full_name) for c in workflow.counsellors(db, user)],
            "consent_kinds": workflow.CONSENTS, "way": workflow.way, "stages": workflow.STAGES,
            "ai": bool(settings.ai_model), "promise_kinds": given.KINDS,
            "promises": given.described(db, user, lead.id),
            "adapters": channels.ADAPTERS, "templates": channels.TEMPLATES,
        }

    def lead_page(request, user, db, lead, status=200, error=None, draft=None, queue=None):
        if user.role == "counsellor" and queue is None:
            queue = queue_of(db, user)
        context = student_context(db, user, lead) | {
            "error": error, "draft": draft or ("", ""), "queue": queue, "open_id": lead.id,
            "done": "" if error else student_page.DONE.get(request.query_params.get("done"), ""),
            "used": len(access.viewed_last_hour(db, user)), "limit": settings.view_limit_per_hour,
        }
        db.commit()
        return page(request, "student.html", status, **context)

    @app.get("/leads/{lead_id}")
    def lead_detail(request: Request, lead_id: int = PathParam(ge=1, le=MAX_ID),
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
        lead, refusal = open_lead(request, lead_id, user, db)
        return refusal or lead_page(request, user, db, lead)

    @app.get("/leads/{lead_id}/updates")
    def lead_updates(request: Request, lead_id: int = PathParam(ge=1, le=MAX_ID),
                     after: int = Query(0, ge=0, le=MAX_ID), seen: str = Query("", max_length=12),
                     user: User = Depends(polling_user), db: Session = Depends(get_db)):
        """The open student page asks every few seconds for new messages."""
        mine = db.scalar(access.visible_leads(user).where(Lead.id == lead_id))
        new = mine and student_page.version(db, lead_id) != seen
        lead, refusal = open_lead(request, lead_id, user, db) if new else (None, None)
        if lead is None:
            db.commit()
            # 286 tells HTMX to stop asking: reassigned, or over the hourly limit.
            stop = refusal or not mine
            return Response(status_code=286 if stop else 204,
                            headers={"HX-Reswap": "none"} if stop else None)
        context = student_context(db, user, lead, after)
        db.commit()
        return page(request, "_updates.html", oob=True, draft=("", ""), **context)

    # ---- audit log (manager only) ----

    @app.get("/audit")
    def audit_log(request: Request, number: int = Query(1, alias="page", ge=1, le=100_000),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            record(db, "audit.refused", actor_id=user.id, detail="not_permitted")
            db.commit()
            return message(request, 403, "Only the manager reads the audit log",
                           "Ask your manager if you need to know what it says.", user)
        ok, _count, _head, chain = audit.verify(db, settings.audit_key)
        total = db.scalar(select(func.count(AuditEvent.id)))
        rows = db.execute(
            select(AuditEvent, User.username)
            .outerjoin(User, User.id == AuditEvent.actor_id)
            .order_by(AuditEvent.id.desc()).offset((number - 1) * 50).limit(50)
        ).all()
        db.commit()
        rows = [(event, username, words.when(datetime.fromisoformat(event.ts)))
                for event, username in rows]
        return page(request, "audit.html", user=user, rows=rows, ok=ok, chain=chain,
                    number=number, pages=max(1, -(-total // 50)))

    # ---- office devices (manager only) ----

    def not_manager(request, user, db):
        record(db, "devices.refused", actor_id=user.id, detail="not_permitted")
        db.commit()
        return message(request, 403, "Only the manager opens this page",
                       "Ask your manager to add, revoke or restore a computer.", user)

    @app.get("/devices")
    def device_list(request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        return security_page(request, user, db)

    @app.post("/devices/trace")
    def trace_code(request: Request, code: str = Form("", max_length=40),
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        event = trace.find(db, settings.audit_key, code)
        if event is None:
            return security_page(request, user, db, 404, trace_error="That code did not come from "
                                 "this system. Check it against the photo and try again.")
        record(db, "leak.traced", actor_id=user.id, lead_id=event.lead_id,
               detail=f"event={event.id}")
        return security_page(request, user, db, traced=trace.describe(db, event))

    @app.post("/devices/{device_id}/lift-lock")
    def lift_device_lock(request: Request, device_id: int = PathParam(ge=1, le=MAX_ID),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        lockout.clear_device(db, device_id)
        record(db, "login.lock_lifted", actor_id=user.id, detail=f"device={device_id}")
        db.commit()
        return RedirectResponse("/devices", status_code=303)

    def security_page(request, user, db, status=200, traced=None, trace_error=None):
        rows = db.scalars(select(Device).order_by(Device.id)).all()
        denied = [{
            "id": event.id, "when": words.when(datetime.fromisoformat(event.ts)),
            "what": DENIED[event.action], "who": name or "Nobody signed in", "lead": event.lead_id,
            "why": next((CODES[w] for w in event.detail.split() if w in CODES), "")}
            for event, name in db.execute(
                select(AuditEvent, User.full_name).outerjoin(User, User.id == AuditEvent.actor_id)
                .where(AuditEvent.action.in_(DENIED)).order_by(AuditEvent.id.desc()).limit(12))]
        ok, _count, _head, chain = audit.verify(db, settings.audit_key)
        unusual, locked = watch.unusual(db), lockout.locks(db, settings, devices=rows)[1]
        db.commit()
        return page(request, "security.html", status, user=user, devices=rows, denied=denied, ok=ok, chain=chain,
                    current=request.state.device_id, unusual=unusual, traced=traced, locked=locked,
                    trace_error=trace_error)

    @app.post("/devices/{device_id}/revoke")
    def device_revoke(request: Request, device_id: int = PathParam(ge=1, le=MAX_ID),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
        if user.role != "manager":
            return not_manager(request, user, db)
        device = db.get(Device, device_id)
        if device is None:
            db.commit()
            return message(request, 404, "That device is not registered",
                           "The list on the security page shows every device.", user)
        devices.set_status(db, settings.audit_key, device, "revoked", actor_id=user.id)
        db.commit()
        return RedirectResponse("/devices", status_code=303)

    crm = SimpleNamespace(
        settings=settings, protector=protector, get_db=get_db, current_user=current_user,
        record=record, record_view=record_view, page=page, message=message, open_lead=open_lead, lead_page=lead_page,
        polling_user=polling_user, postman=postman, is_demo=is_demo, queue=queue_of, list_rows=list_rows)
    for routes in (home, channel_routes, workflow_routes, staff, notify, automatic, sheet, given, ai, costs):
        routes.add(app, crm)
    return app
