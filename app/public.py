"""The public website: an enquiry form and web chat for students.

A separate process from the CRM. It can only drop submissions into the
public_inbox table: SQLite itself refuses it every read and every other table.
It says "thank you" to everyone, so it never reveals who is already a lead.
"""
import hashlib
import hmac
import json
import logging
import sqlite3
import threading
from collections import deque
from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Form, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import event, insert
from starlette.exceptions import HTTPException

from . import attention, clock, sheet
from .db import make_engine
from .gate import IP_HEADER, SECRET_HEADER
from .models import Base, PublicInbox
from .protect import Protector

HERE = Path(__file__).parent
log = logging.getLogger("educrm.public")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def public_secret(settings) -> str:
    """Caddy's secret for this site. Knowing it does not reveal the office one."""
    return hmac.new(settings.proxy_secret.encode(), b"public", hashlib.sha256).hexdigest()


def _insert_only(action, table, _column, _database, _trigger):
    allowed = (action == sqlite3.SQLITE_TRANSACTION
               or (action == sqlite3.SQLITE_INSERT and table == PublicInbox.__tablename__)
               # SQLAlchemy asks this once per engine; it reads no data
               or (action == sqlite3.SQLITE_PRAGMA and table == "read_uncommitted"))
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


def insert_only_engine(url: str):
    engine = make_engine(url)

    @event.listens_for(engine, "connect")
    def _restrict(connection, _record):
        connection.set_authorizer(_insert_only)

    return engine


class HourlyLimit:
    def __init__(self, per_client: int, total: int):
        self.per_client, self.total = per_client, total
        self._posts = deque()  # (time, address)
        self._lock = threading.Lock()

    def allow(self, address: str) -> bool:
        now = clock.now()
        with self._lock:
            while self._posts and now - self._posts[0][0] >= timedelta(hours=1):
                self._posts.popleft()
            mine = sum(1 for _time, who in self._posts if who == address)
            if mine >= self.per_client or len(self._posts) >= self.total:
                return False
            self._posts.append((now, address))
            return True


def create_public_app(settings) -> FastAPI:
    # Imported here: channels is CRM code, and only its two format checks are used.
    from .channels import valid_email, valid_phone

    logging.getLogger("uvicorn.access").disabled = True
    setup = make_engine(settings.database_url)
    Base.metadata.create_all(setup)
    setup.dispose()
    engine = insert_only_engine(settings.database_url)
    protector = Protector(settings.encryption_key, settings.hash_key)
    limit = HourlyLimit(settings.public_posts_per_hour, settings.public_posts_per_hour_total)
    secret = public_secret(settings)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals["office"] = settings.office_name

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.engine = engine
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def reply(request, status, text, ok=False):
        """A fragment for HTMX, a small page otherwise. Fixed text only."""
        name = "_public_reply.html" if request.headers.get("hx-request") else "public_reply.html"
        # HTMX only swaps the fragment in for a 2xx or 429 answer.
        return templates.TemplateResponse(request, name, {"text": text, "ok": ok},
                                          status_code=status)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        try:
            given = request.headers.get(SECRET_HEADER, "").encode()
            if not settings.proxy_secret or not hmac.compare_digest(given, secret.encode()):
                response = HTMLResponse("Not available.", status_code=403)
            else:
                response = await call_next(request)
        except Exception as error:
            log.error("Unhandled %s", type(error).__name__)
            response = HTMLResponse("Your message was not sent. Please go back and try again.", status_code=500)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(RequestValidationError)
    def bad_request(request: Request, _error):
        return reply(request, 400, "Please check the form and try again.")

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException):
        return reply(request, error.status_code, "This page is not available.")

    def accept(request, channel, phone, email, **fields):
        if not limit.allow(request.headers.get(IP_HEADER, "")):
            log.warning("Public form limit reached")
            return reply(request, 429, "Too many messages. Please try again later.")
        phone, email = phone.strip(), email.strip()
        if (phone and not valid_phone(phone)) or (email and not valid_email(email)) \
                or not (phone or email):
            return reply(request, 422, "Please give a valid phone number or email address.")
        payload = json.dumps({"channel": channel, "phone": phone, "email": email, **fields})
        with engine.begin() as connection:
            connection.execute(insert(PublicInbox.__table__).values(
                payload_enc=protector.encrypt(payload), created_at=clock.now()))
        return reply(request, 200, "Thank you. A counsellor will contact you.", ok=True)

    @app.get("/")
    def home(request: Request, course: str = Query("", max_length=80)):
        """The course sheet comes from a file that the CRM writes, not from the database."""
        book = sheet.from_file(settings)
        return templates.TemplateResponse(request, "public_home.html", {
            "courses": settings.courses, "chosen": course if course in settings.courses else "",
            "sheet": book, "demo": book["demo"], "reply_hours": attention.REPLY_HOURS,
            "office_facts": [(label, book["office"][f]) for f, label in sheet.OFFICE.items()
                             if book["office"][f]]})

    @app.post("/enquiry")
    def enquiry(request: Request, name: str = Form(max_length=100),
                phone: str = Form("", max_length=30), email: str = Form("", max_length=200),
                contact: str = Form("", max_length=200),
                course: str = Form("", max_length=80), city: str = Form("", max_length=50),
                text: str = Form("", max_length=2000), age: int = Form(ge=10, le=99),
                consent: Literal["yes"] = Form()):
        if contact:
            phone, email = ("", contact) if "@" in contact else (contact, "")
        return accept(request, "webform", phone, email, name=name, city=city, text=text, age=age,
                      consent=True, course=course if course in settings.courses else "")

    @app.post("/chat")
    def chat(request: Request, contact: str = Form(max_length=200),
             name: str = Form("", max_length=100), text: str = Form(max_length=2000),
             consent: Literal["yes"] = Form()):
        email = contact if "@" in contact else ""
        return accept(request, "webchat", "" if email else contact, email, name=name, text=text,
                      consent=True)

    return app
