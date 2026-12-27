"""The evaluation copy: strangers stay out, and a code registers a browser."""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import gate, live
from app.models import Device, Lead
from app.protect import Protector

CODE, PASSWORD = "judges-only-code", "test-password-only-123"


@pytest.fixture(scope="module")
def shared():
    copy = live.Live(CODE, PASSWORD)
    yield copy
    copy.world.close()


@pytest.fixture
def copy(shared):
    shared.wrong._posts.clear()
    with shared.world.crm.state.sessions() as db:
        db.execute(text("delete from devices"))
        db.commit()
    return shared


def browser(copy, **options):
    return TestClient(copy, base_url="https://live.test", follow_redirects=False, **options)


def enter(client, code=CODE, **headers):
    return client.post("/evaluation", data={"code": code}, headers=headers)


@pytest.fixture
def judge(copy):
    client = browser(copy)
    assert enter(client).status_code == 303
    return client


def sign_in(client, username="counsellor1"):
    assert client.post("/login", data={"username": username, "password": PASSWORD}).status_code == 303
    return client


def names(copy):
    with copy.world.crm.state.sessions() as db:
        found = [(d.name, d.status) for d in db.scalars(select(Device).order_by(Device.id))]
        db.commit()
    return found


def test_a_stranger_sees_the_refusal_and_the_code_form(copy):
    for path in ("/", "/login", "/leads/1", "/static/style.css", "/evaluation"):
        page = browser(copy).get(path)
        assert page.status_code == 403
        assert "no office device certificate" in page.text and "Judging EduCRM?" in page.text
        assert live.NOTICE in page.text and "Load fresh" not in page.text
        assert int(page.headers["content-length"]) == len(page.content)
        assert "form-action 'self'" in page.headers["content-security-policy"]


def test_forged_headers_are_removed(copy, judge):
    with copy.world.crm.state.sessions() as db:
        fingerprint = db.scalar(select(Device.fingerprint))
        db.commit()
    secret = copy.world.settings.proxy_secret  # even with the real secret
    page = browser(copy).get("/login", headers={
        gate.SECRET_HEADER: secret, gate.IP_HEADER: "127.0.0.1", gate.FINGERPRINT_HEADER: fingerprint,
        "X-EduCRM-Anything": "1"})
    assert page.status_code == 403
    # and a judge's own false headers do not replace ours
    assert judge.get("/login", headers={gate.SECRET_HEADER: "x", gate.FINGERPRINT_HEADER: "b" * 64}
                     ).status_code == 200


def test_the_right_code_registers_a_numbered_device(copy):
    first, second = browser(copy), browser(copy)
    answer = enter(first)
    cookie = answer.headers["set-cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Secure", "Path=/", "SameSite=lax"))
    assert enter(second).status_code == 303
    assert names(copy) == [("Judge 1", "active"), ("Judge 2", "active")]
    page = first.get("/login")
    assert page.status_code == 200 and "Judge 1" in page.text and live.NOTICE in page.text
    assert enter(first).status_code == 303 and len(names(copy)) == 2  # already in


def test_a_changed_cookie_is_no_device(copy, judge):
    token, signature = judge.cookies[live.COOKIE].split(".")
    for value in (f"{token[:-1]}{'0' if token[-1] != '0' else '1'}.{signature}", f"{token}.", token,
                  f"{token}.{'0' * 64}", ".", "é"):
        page = browser(copy).get("/login", headers={"Cookie": f"{live.COOKIE}={value}".encode()})
        assert page.status_code == 403 and "no office device certificate" in page.text


def test_a_wrong_code_is_refused(copy):
    client = browser(copy)
    for code in ("", "wrong", CODE.upper(), "é" * 90):
        page = enter(client, code)
        assert page.status_code == 403 and "not the code" in page.text and live.COOKIE not in client.cookies
    assert names(copy) == []


def test_too_many_wrong_codes_from_one_visitor(copy):
    client, here = browser(copy), {"X-Forwarded-For": "192.0.2.1, 10.0.0.1"}
    for _ in range(live.WRONG_PER_VISITOR):
        assert enter(client, "wrong", **here).status_code == 403
    assert enter(client, **here).status_code == 429  # even the right one
    assert enter(browser(copy), **{"X-Forwarded-For": "192.0.2.2"}).status_code == 303


def test_too_many_wrong_codes_in_all(copy, judge, later):
    client = browser(copy)
    for n in range(live.WRONG_IN_ALL):
        copy.wrong.allow(f"198.51.100.{n}")
    assert enter(client, **{"X-Forwarded-For": "192.0.2.9"}).status_code == 429
    assert judge.get("/login").status_code == 200  # those inside are not affected
    later(minutes=61)
    assert enter(client).status_code == 303


def test_at_most_fifty_devices(copy, monkeypatch):
    monkeypatch.setattr(live, "MOST_DEVICES", 2)
    assert [enter(browser(copy)).status_code for _ in range(3)] == [303, 303, 403]


def test_the_manager_can_revoke_a_judge(copy, judge):
    manager = browser(copy)
    enter(manager)
    sign_in(manager, "manager")
    with copy.world.crm.state.sessions() as db:
        first = db.scalar(select(Device.id).where(Device.name == "Judge 1"))
        db.commit()
    assert "Judge 1" in manager.get("/devices").text
    assert manager.post(f"/devices/{first}/revoke").status_code == 303
    page = judge.get("/login")
    assert page.status_code == 403 and "has been revoked" in page.text
    assert judge.post("/evaluation", data={"fresh": "yes"}).status_code == 403
    assert names(copy)[0] == ("Judge 1", "revoked")


def test_masking_and_roles_are_the_same_as_in_the_office(copy, judge):
    page = sign_in(judge).get("/leads/1")
    assert page.status_code == 200 and live.NOTICE in page.text
    with copy.world.crm.state.sessions() as db:
        lead = db.get(Lead, 1)
        keys = copy.world.settings
        phone = Protector(keys.encryption_key, keys.hash_key).decrypt(lead.phone_enc)
        phone = re.sub(r"\D", "", phone)[-10:]
        db.commit()
    assert phone not in re.sub(r"\D", "", page.text)
    assert judge.get("/leads/2").status_code == 404
    assert judge.get("/devices").status_code == 403


def test_forms_from_other_websites_are_refused(copy, judge):
    evil = {"Origin": "https://evil.test"}
    assert enter(browser(copy), **evil).status_code == 403 and len(names(copy)) == 1
    assert judge.post("/evaluation", data={"fresh": "yes"}, headers=evil).status_code == 403


def test_very_long_posts_are_refused(copy, judge):
    assert judge.post("/login", content=b"a" * (live.LARGEST_POST + 1)).status_code == 413
    assert judge.post("/ask/chat", content=iter([b"a"])).status_code == 413  # no length given


# ---- the students' website ----

def test_the_public_site_works_under_ask(copy):
    client = browser(copy)
    assert client.get("/ask").headers["location"] == "/ask/"
    page = client.get("/ask/")
    assert page.status_code == 200 and live.NOTICE in page.text and "/evaluation" not in page.text
    links = re.findall(r'(?:href|src|action|hx-post)="(/[^"]*)"', page.text)
    assert len(links) > 8 and all(link.startswith("/ask/") for link in links)
    for link in {link for link in links if "/static/" in link}:
        assert client.get(link).status_code == 200
    chosen = client.get("/ask/?course=MBA").text
    assert re.search(r"<option[^>]*selected[^>]*>MBA", chosen)
    assert "This page is not available" in client.get("/ask/leads/1").text


def test_an_enquiry_reaches_a_counsellor(copy, judge):
    answer = browser(copy).post("/ask/enquiry", data={
        "name": "Visiting Student", "contact": "00000 99999", "course": "MBA", "age": "20",
        "text": "Is there a bus?", "consent": "yes"})
    assert answer.status_code == 200 and "Thank you" in answer.text and 'href="/ask/"' in answer.text
    sign_in(judge, "manager").get("/leads")
    with copy.world.crm.state.sessions() as db:
        lead = db.scalar(select(Lead).where(Lead.full_name == "Visiting Student"))
        db.commit()
    assert lead is not None


def test_the_public_part_still_cannot_read(copy):
    with pytest.raises(Exception) as error, copy.world.ask.state.engine.connect() as connection:
        connection.execute(text("select count(*) from leads"))
    assert isinstance(error.value.orig, sqlite3.DatabaseError)


def test_the_public_part_gets_no_cookies_or_office_secret(copy, judge, monkeypatch):
    seen = {}

    async def spy(scope, _receive, send):
        seen.update(scope["headers"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})
    monkeypatch.setattr(copy.world, "ask", spy)
    judge.get("/ask/")
    assert b"cookie" not in seen and gate.FINGERPRINT_HEADER.encode() not in seen
    assert seen[gate.SECRET_HEADER.encode()] != copy.world.settings.proxy_secret.encode()


# ---- fresh data, health and starting ----

def test_fresh_data_signs_everyone_out():
    copy = live.Live(CODE, PASSWORD)
    with browser(copy) as client:  # runs the background worker too
        enter(client)
        other = browser(copy)
        enter(other)
        for person in (client, other):
            sign_in(person)
        page = client.get("/evaluation")
        assert "signs everyone out" in page.text and live.NOTICE in page.text
        old = copy.world
        assert client.post("/evaluation", data={"fresh": "yes"}).status_code == 303
        assert copy.world is not old and copy.world.settings.encryption_key != old.settings.encryption_key
        assert client.get("/home").headers["location"] == "/login"  # signed out, still registered
        assert other.get("/home").status_code == 403
        assert names(copy) == [("Judge 1", "active")]
        assert client.post("/evaluation", data={"fresh": "yes"}).status_code == 429
        assert other.post("/evaluation", data={"fresh": "yes"}).status_code == 403


def test_the_health_address_touches_no_data(copy, monkeypatch):
    monkeypatch.setattr(copy, "world", None)
    answer = browser(copy).get("/healthz")
    assert answer.status_code == 200 and answer.text == "ok"


GOOD = {"LIVE_CODE": CODE, "DEMO_PASSWORD": PASSWORD}


@pytest.mark.parametrize("name", ["EMAIL_ADDRESS", "EMAIL_PASSWORD", "AI_MODEL", "DATABASE_URL"])
def test_it_refuses_to_start_with_real_settings(name):
    for environ, file_values in ((GOOD | {name: "x"}, {}), (GOOD, {name: "x"})):
        with pytest.raises(SystemExit, match=name):
            live.check_environment(environ, file_values)


def test_it_needs_a_code_and_a_password_from_the_host():
    assert live.check_environment(GOOD, {}) == (CODE, PASSWORD)
    for bad in ({}, {"LIVE_CODE": CODE}, {"DEMO_PASSWORD": PASSWORD}, GOOD | {"LIVE_CODE": "short"},
                GOOD | {"LIVE_CODE": PASSWORD}):
        with pytest.raises(SystemExit) as error:
            live.check_environment(bad, GOOD)  # the file does not count
        assert CODE not in str(error.value) and PASSWORD not in str(error.value)


def test_it_never_uses_the_owners_database(copy):
    assert "educrm-live-" in copy.world.settings.database_url
