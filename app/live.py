"""The evaluation copy, a public web address for judges: python -m app.live

An office certificate cannot reach us through a web host, so this wrapper stands in for
Caddy. It believes nothing the visitor says about their device: it removes every X-EduCRM-*
header and adds its own, with a fingerprint taken from a signed cookie. A browser gets that
cookie by entering LIVE_CODE. The gate behind it is the same one the office uses.

Everything is made up and lives in a temporary folder with new keys at each start.
"""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import os
import secrets
import sys
import tempfile
from datetime import timedelta
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs

from cryptography.fernet import Fernet
from dotenv import dotenv_values
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from . import clock, devices, gate, gate_page, seed
from .config import ROOT, Settings
from .models import Device, SystemState
from .public import HourlyLimit, create_public_app, public_secret
from .web import HEADERS, _cross_site, create_app

COOKIE = "__Host-educrm_device"
MOST_DEVICES = 50
WRONG_PER_VISITOR, WRONG_IN_ALL = 10, 100  # codes in an hour
LARGEST_POST = 64 * 1024
FRESH_EVERY = timedelta(minutes=1)
OFFICE_ADDRESS = "127.0.0.1"  # on the default allowlist

NOTICE = ("Evaluation copy with made-up data. Do not enter real details. "
          "Here a code stands in for the office certificate and network check.")
LINKS = ' <a href="/ask/">Students\' website</a> <a href="/evaluation">Load fresh demo data</a>'

_STYLE = (
    ".evaluation{background:var(--blue-tint);padding:6px 16px;margin:0}"
    "*{box-sizing:border-box}a{color:var(--blue)}main{margin:64px auto 0}"
    ".code{max-width:640px;margin:0 auto 64px;padding:24px 24px 24px 118px;"
    "background:var(--sheet);border-top:1px solid var(--rule)}"
    "h2{font-size:17px;line-height:24px;margin:0 0 8px}label{display:block}"
    "input{display:block;width:100%;height:38px;margin:4px 0 16px;padding:0 8px;font:inherit;"
    "border:1px solid var(--control);border-radius:var(--radius)}"
    "button{min-height:38px;padding:0 12px;font:inherit;font-weight:600;color:var(--sheet);"
    "background:var(--blue);border:0;border-radius:var(--radius);cursor:pointer}"
    ":focus-visible{outline:2px solid var(--blue);outline-offset:2px}"
    ".wrong{color:var(--red)}.single{padding-left:24px;margin-top:64px;border:0}"
    "@media(max-width:700px){main,.code{margin-left:0;margin-right:0}.code{padding-left:24px}}")
_HASH = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()
POLICY = (gate_page.POLICY.replace("style-src ", f"style-src 'sha256-{_HASH}' ")
          .replace("form-action 'none'", "form-action 'self'"))


def check_environment(environ, file_values) -> tuple[str, str]:
    """(code, demo password), or a refusal to start. The two come from the host only."""
    for name in ("EMAIL_ADDRESS", "EMAIL_PASSWORD", "AI_MODEL", "DATABASE_URL"):
        if environ.get(name) or file_values.get(name):
            raise SystemExit(f"{name} is set. The evaluation copy uses made-up data only, "
                             "with no real email, AI model or existing database.")
    code, password = (environ.get(n, "").strip() for n in ("LIVE_CODE", "DEMO_PASSWORD"))
    if len(code) < 10 or len(password) < 12:
        raise SystemExit("Set LIVE_CODE (10 or more characters) and DEMO_PASSWORD (12 or more) "
                         "in the host's settings.")
    if code == password:
        raise SystemExit("LIVE_CODE and DEMO_PASSWORD must be different.")
    return code, password


class World:
    """One set of keys, one temporary database with demo data, and the two applications."""

    def __init__(self, password: str):
        self.folder = tempfile.TemporaryDirectory(prefix="educrm-live-", ignore_cleanup_errors=True)
        self.settings = Settings(
            database_url=f"sqlite:///{(Path(self.folder.name) / 'live.db').as_posix()}",
            encryption_key=Fernet.generate_key().decode(), hash_key=secrets.token_urlsafe(32),
            audit_key=secrets.token_urlsafe(32), proxy_secret=secrets.token_urlsafe(32),
            demo_password=password, public_port=0)
        seed.seed(self.settings)
        self.crm = create_app(self.settings)
        self.ask = create_public_app(self.settings)
        with self.crm.state.sessions() as db:
            if db.get(SystemState, "demo_data") is None:
                raise SystemExit("This is not the demo data.")
            db.commit()

    async def start(self) -> None:
        self.running = self.crm.router.lifespan_context(self.crm)
        await self.running.__aenter__()

    async def stop(self) -> None:
        await self.running.__aexit__(None, None, None)
        self.close()

    def close(self) -> None:
        self.crm.state.sessions.kw["bind"].dispose()
        self.ask.state.engine.dispose()
        self.folder.cleanup()

    def is_registered(self, fingerprint: str) -> bool:
        with self.crm.state.sessions() as db:
            found = db.scalar(select(Device.id).where(Device.fingerprint == fingerprint,
                                                      Device.status == "active"))
            db.commit()
        return found is not None

    def register(self, fingerprint: str) -> bool:
        """False if every place is taken. The transaction holds the lock, so 50 means 50."""
        with self.crm.state.sessions() as db:
            count = db.scalar(select(func.count(Device.id)))
            if count < MOST_DEVICES:
                devices.register(db, self.settings.audit_key, fingerprint, f"Judge {count + 1}",
                                 "manager")
            db.commit()
        return count < MOST_DEVICES


class WrongCodes(HourlyLimit):
    """`allow` counts a wrong code; `full` only looks."""

    def full(self, address: str) -> bool:
        now = clock.now()
        recent = [who for at, who in list(self._posts) if now - at < timedelta(hours=1)]
        return len(recent) >= self.total or recent.count(address) >= self.per_client


def visitor(request: Request) -> str:
    """Only for counting. A visitor can invent this address, so there is a limit for all too."""
    first = request.headers.get("x-forwarded-for", "").partition(",")[0].strip()
    try:
        return str(ipaddress.ip_address(first))
    except ValueError:
        return request.client.host if request.client else ""


class Live:
    def __init__(self, code: str, password: str):
        self.code, self.password = code, password
        self.cookie_key = secrets.token_bytes(32)
        self.wrong = WrongCodes(WRONG_PER_VISITOR, WRONG_IN_ALL)
        self.loading = asyncio.Lock()
        # Checking one password takes 64 MB for a moment, and a free host has 512.
        self.changes = asyncio.Semaphore(2)
        self.loaded_at = clock.now() - FRESH_EVERY
        self.world = World(password)

    # ---- the device cookie ----

    def _sign(self, token: str) -> str:
        return hmac.new(self.cookie_key, token.encode(), hashlib.sha256).hexdigest()

    def fingerprint(self, request: Request) -> str:
        """From our own cookie. Anything we did not sign counts as no device at all."""
        try:
            value = SimpleCookie(request.headers.get("cookie", "")).get(COOKIE)
        except CookieError:
            return ""
        token, _, signature = (value.value if value else "").partition(".")
        if not token or not hmac.compare_digest(signature.encode(), self._sign(token).encode()):
            return ""
        return hashlib.sha256(token.encode()).hexdigest()

    # ---- requests ----

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self._lifespan(receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close"})
        request = Request(scope, receive)
        await (await self._answer(request))(scope, receive, send)

    async def _lifespan(self, receive, send):
        await receive()
        await self.world.start()
        await send({"type": "lifespan.startup.complete"})
        await receive()
        await self.world.stop()
        await send({"type": "lifespan.shutdown.complete"})

    async def _answer(self, request: Request):
        path = request.url.path
        if path == "/healthz":
            return PlainTextResponse("ok")
        if request.method not in ("GET", "HEAD"):
            size = request.headers.get("content-length", "")
            if "transfer-encoding" in request.headers or not size.isdecimal() or int(size) > LARGEST_POST:
                return PlainTextResponse("Too long.", status_code=413)
        if path == "/ask":
            return RedirectResponse("/ask/", status_code=307)
        if path.startswith("/ask/"):
            world = self.world
            return await self._pass(request, world.ask, root_path="/ask", keep_cookies=False, ours={
                gate.SECRET_HEADER: public_secret(world.settings), gate.IP_HEADER: visitor(request)})
        if path == "/evaluation":
            return await self._evaluation(request)
        if request.method == "POST":
            async with self.changes:
                return await self._crm(request)
        return await self._crm(request)

    async def _crm(self, request, error="", status=None, method=None, path=None):
        """The CRM's own answer. If its gate refuses, the code form goes below the refusal."""
        response = await self._pass(request, self.world.crm, method=method, path=path, links=LINKS, ours={
            gate.SECRET_HEADER: self.world.settings.proxy_secret, gate.IP_HEADER: OFFICE_ADDRESS,
            gate.FINGERPRINT_HEADER: self.fingerprint(request)})
        if response.headers.get("content-security-policy") == gate_page.POLICY:
            wrong = f'<p class="wrong" role="alert">{error}</p>' if error else ""
            response = _with(response, LINKS, "")
            response = _with(response, "</head>", f"<style>{_STYLE}</style></head>")
            response = _with(response, "</body>", (
                '<form class="code" method="post" action="/evaluation"><h2>Judging EduCRM? Enter the '
                f'evaluation code.</h2>{wrong}<label>Evaluation code<input name="code" required '
                'maxlength="100" autocomplete="off" autocapitalize="none" spellcheck="false"></label>'
                "<button>Register this browser</button></form></body>"))
            response.headers["content-security-policy"] = POLICY
            response.status_code = status or response.status_code
        return response

    async def _pass(self, request, app, ours, root_path="", keep_cookies=True, method=None,
                    path=None, links=""):
        """Hand the request to one of the applications and collect its answer."""
        dropped = () if keep_cookies else (b"cookie",)
        headers = [(k, v) for k, v in request.scope["headers"]
                   if not k.lower().startswith(b"x-educrm") and k.lower() not in dropped]
        headers += [(k.encode(), v.encode()) for k, v in ours.items()]
        scope = {**request.scope, "headers": headers, "root_path": root_path, "state": {}}
        if path:
            scope |= {"method": method, "path": path, "raw_path": path.encode(), "query_string": b""}
        start, parts = {}, []

        async def collect(message):
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                parts.append(message.get("body", b""))

        await app(scope, request.receive, collect)
        response = HTMLResponse(b"".join(parts), status_code=start["status"])
        response.raw_headers = [(k.lower(), v) for k, v in start["headers"]]
        kind = response.headers.get("content-type", "")
        if kind.startswith("text/html"):
            notice = f'<p class="evaluation">{NOTICE}{links}</p>'
            response = _with(response, "<body>", f"<body>{notice}")
        elif response.status_code == 200 and request.url.path.startswith(("/static/", "/ask/static/")):
            response.headers["cache-control"] = "private, max-age=3600"  # the fonts are large
        return response

    # ---- the code, and fresh data ----

    async def _evaluation(self, request: Request):
        mine = self.fingerprint(request)
        inside = bool(mine) and await run_in_threadpool(self.world.is_registered, mine)
        if request.method in ("GET", "HEAD"):
            return self._fresh_page() if inside else await self._crm(request)
        if request.method != "POST" or _cross_site(request):
            return PlainTextResponse("Request refused.", status_code=403)
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        if "fresh" in form and inside:
            return await self._load_fresh(mine)
        if inside:
            return RedirectResponse("/", status_code=303)

        async def refuse(status, text):
            return await self._crm(request, text, status, method="GET", path="/evaluation")

        # No await between looking and counting, so parallel guesses cannot slip through.
        address = visitor(request)
        if self.wrong.full(address):
            return await refuse(429, "Too many wrong codes. Try again in an hour.")
        typed = form.get("code", [""])[0].strip()
        if not hmac.compare_digest(typed.encode(), self.code.encode()):
            self.wrong.allow(address)
            return await refuse(403, "That is not the code. Check it and try again.")
        token = secrets.token_hex(32)
        if not await run_in_threadpool(self.world.register, hashlib.sha256(token.encode()).hexdigest()):
            return await refuse(403, f"All {MOST_DEVICES} places are taken. Someone who is already in "
                                     "can load fresh demo data, which frees them.")
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, f"{token}.{self._sign(token)}", max_age=7 * 24 * 3600,
                            secure=True, httponly=True, samesite="lax", path="/")
        return response

    def _fresh_page(self, error: str = "", status: int = 200):
        wrong = f'<p class="wrong" role="alert">{error}</p>' if error else ""
        style = f"<style>{gate_page._STYLE}</style><style>{_STYLE}</style>"
        return HTMLResponse(
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><title>Fresh demo data</title>{style}'
            f'</head><body><p class="evaluation">{NOTICE}</p><header>EduCRM</header>'
            f'<form class="code single" method="post" action="/evaluation"><h2>Load fresh demo data</h2>{wrong}'
            "<p>This signs everyone out, including other judges, and they must enter the evaluation "
            "code again. It deletes everything done so far, and lifts every lock and hourly limit.</p>"
            '<p>It can take half a minute.</p><button name="fresh" value="yes">Load fresh demo data'
            '</button> <a href="/">Back to EduCRM</a></form></body></html>',
            status_code=status, headers=HEADERS | {"Content-Security-Policy": POLICY})

    async def _load_fresh(self, mine: str):
        if self.loading.locked() or clock.now() - self.loaded_at < FRESH_EVERY:
            return self._fresh_page("Fresh data was loaded less than a minute ago. Try again shortly.", 429)
        async with self.loading:
            world = await run_in_threadpool(World, self.password)
            await run_in_threadpool(world.register, mine)
            await world.start()
            old, self.world, self.loaded_at = self.world, world, clock.now()
            await old.stop()
        return RedirectResponse("/login", status_code=303)


def _with(response, old: str, new: str):
    """The same answer with one piece of its page replaced."""
    response.body = response.body.replace(old.encode(), new.encode(), 1)
    if "content-length" in response.headers:
        response.headers["content-length"] = str(len(response.body))
    return response


def main() -> None:
    import uvicorn

    code, password = check_environment(os.environ, dotenv_values(ROOT / ".env"))
    print("Making the demo data.", flush=True)
    live = Live(code, password)
    uvicorn.run(live, host="0.0.0.0", port=int(os.getenv("PORT") or 10000), access_log=False,
                proxy_headers=False, server_header=False)


if __name__ == "__main__":
    sys.exit(main())
