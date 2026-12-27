"""The public site can write to its drop box and do nothing else."""
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DatabaseError

from app import gate
from app.models import Interaction, PublicInbox
from app.protect import Protector
from app.public import create_public_app, public_secret

from .conftest import gateway_headers, office_client


def visitor(settings, ip="203.0.113.9", **changes):
    settings = replace(settings, **changes)
    return TestClient(create_public_app(settings), base_url="https://testserver", headers={
        gate.SECRET_HEADER: public_secret(settings), gate.IP_HEADER: ip})


def rows(app, model):
    with app.state.sessions() as s:
        return s.scalars(select(model)).all()


ENQUIRY = {"name": "Asha", "phone": "+91 00000 00001", "course": "MBA", "text": "fees?",
           "age": "19", "consent": "yes"}


def test_enquiry_and_chat_reach_the_timeline(app, settings, login):
    public = visitor(settings)
    assert public.get("/").status_code == 200
    assert public.post("/enquiry", data=ENQUIRY).status_code == 200
    assert public.post("/chat", data={"contact": "+91 00000 00001", "text": "hello?",
                                      "consent": "yes"}).status_code == 200
    assert len(rows(app, PublicInbox)) == 2
    page = login("counsellor1").get("/leads/1").text
    assert "fees?" in page and "hello?" in page and "sender not verified" in page
    assert rows(app, PublicInbox) == []


def test_answer_is_the_same_for_known_and_unknown_people(app, settings):
    public = visitor(settings)
    known = public.post("/enquiry", data=ENQUIRY)
    unknown = public.post("/enquiry", data=ENQUIRY | {"phone": "+91 00000 99999"})
    assert (known.status_code, known.text, dict(known.headers)) == \
           (unknown.status_code, unknown.text, dict(unknown.headers))


@pytest.mark.parametrize("path", ["/login", "/leads", "/leads/1", "/review", "/simulator", "/audit",
                                  "/devices", "/enquiry/1", "/openapi.json"])
def test_no_crm_page_exists_there(app, settings, path):
    response = visitor(settings).get(path)
    assert response.status_code == 404


@pytest.mark.parametrize("statement", [
    "SELECT * FROM leads", "SELECT * FROM public_inbox", "SELECT count(*) FROM users",
    "SELECT name FROM sqlite_master", "UPDATE leads SET stage = 'x'", "DELETE FROM public_inbox",
    "INSERT INTO opt_outs VALUES (1, 'x', 'x')", "DROP TABLE leads",
    "INSERT INTO public_inbox (payload_enc, created_at) SELECT phone_enc, created_at FROM leads",
])
def test_the_database_refuses_it_everything_but_its_own_insert(app, settings, statement):
    engine = visitor(settings).app.state.engine
    with pytest.raises(DatabaseError, match="not authorized|prohibited"):
        with engine.connect() as connection:
            connection.execute(text(statement))


def test_drop_box_contents_are_encrypted(app, settings):
    visitor(settings).post("/enquiry", data=ENQUIRY)
    [row] = rows(app, PublicInbox)
    assert "Asha" not in row.payload_enc and "00001" not in row.payload_enc
    data = json.loads(Protector(settings.encryption_key, settings.hash_key).decrypt(row.payload_enc))
    assert data["name"] == "Asha"


def test_rate_limits_per_address_and_overall(app, settings, later):
    public = visitor(settings, public_posts_per_hour=2, public_posts_per_hour_total=3)

    def post(ip):
        return public.post("/enquiry", data=ENQUIRY, headers={gate.IP_HEADER: ip}).status_code
    assert [post("a"), post("a"), post("a")] == [200, 200, 429]
    assert [post("b"), post("c")] == [200, 429]
    assert len(rows(app, PublicInbox)) == 3
    later(minutes=61)
    assert post("a") == 200


def test_bad_input_is_refused_without_echo(app, settings):
    public = visitor(settings)
    for data in (ENQUIRY | {"phone": "12345"}, ENQUIRY | {"phone": ""},
                 ENQUIRY | {"email": "asha-at-home"}, ENQUIRY | {"name": "Z" * 101},
                 ENQUIRY | {"age": ""}, ENQUIRY | {"age": "9"}, ENQUIRY | {"consent": ""},
                 ENQUIRY | {"text": "Z" * 2001}, {}):
        response = public.post("/enquiry", data=data)
        assert response.status_code in (400, 422)
        assert "12345" not in response.text and "asha-at" not in response.text and "ZZ" not in response.text
    assert rows(app, PublicInbox) == []


def test_secrets_of_the_two_sites_are_not_interchangeable(app, settings):
    office = office_client(app, gateway_headers(secret=public_secret(settings)))
    assert gate.REASONS["no_gateway"] in office.get("/login").text
    public = visitor(settings)
    for secret in ("", settings.proxy_secret):
        assert public.get("/", headers={gate.SECRET_HEADER: secret}).status_code == 403


def test_a_damaged_submission_does_not_block_the_crm(app, settings, login):
    from app import clock
    with app.state.sessions() as s:
        s.add(PublicInbox(payload_enc="junk", created_at=clock.now()))
        s.commit()
    visitor(settings).post("/enquiry", data=ENQUIRY | {"phone": "+91 00000 99999"})
    assert login("manager").get("/leads").status_code == 200
    assert rows(app, PublicInbox) == []
    assert len(rows(app, Interaction)) == 1
