"""The masking rule: full phones and emails never leave the server."""
import logging
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.protect import Protector, mask_email, mask_phone

from .conftest import listed_ids


def secrets_of(db, settings):
    """Every full phone and email, in the spellings that could leak."""
    protector = Protector(settings.encryption_key, settings.hash_key)
    values = set()
    for lead in db.leads():
        phone, email = protector.decrypt(lead.phone_enc), protector.decrypt(lead.email_enc)
        digits = re.sub(r"\D", "", phone)
        values |= {phone, digits, digits[-10:], email}
    return values


def assert_clean(text, values):
    assert [v for v in values if v in text] == []


def test_mask_functions():
    assert mask_phone("+91 00000 00042") == "********42"
    assert mask_email("priya.sharma7@example.com") == "p***@example.com"
    assert mask_email("not-an-email") == "***"
    assert mask_phone("12") == "******"


def test_detail_page_shows_only_the_masked_values(login, db, settings):
    response = login("counsellor1").get("/leads/1")
    assert "********01" in response.text
    assert re.search(r"\w\*\*\*@example\.com", response.text)
    assert_clean(response.text, secrets_of(db, settings))


def test_no_response_or_log_contains_a_full_value(app, login, db, settings, caplog, capfd):
    values = secrets_of(db, settings)
    caplog.set_level(logging.DEBUG)
    seen = []
    for username in ("counsellor1", "lead1", "manager"):
        client = login(username)
        listing = client.get("/leads")
        seen.append(listing)
        seen.append(client.get("/leads?page=2", headers={"HX-Request": "true"}))
        for lead_id in listed_ids(listing.text) + list(range(1, 41)) + [999999]:
            seen.append(client.get(f"/leads/{lead_id}"))  # includes refusals and the limit
        seen.append(client.get("/audit"))
    assert {r.status_code for r in seen} == {200, 403, 404, 429}

    everything = "".join(r.text + str(r.headers) + str(r.url) for r in seen)
    assert_clean(everything, values)
    out, err = capfd.readouterr()
    assert_clean(caplog.text + out + err, values)
    assert_clean("".join(f"{e.action} {e.detail} {e.lead_id}" for e in db.events()), values)


def test_error_pages_do_not_echo_input(login):
    client = login("manager")
    typed = "priya@example.com"
    for response in (
        client.get(f"/leads/{typed}"),
        client.get(f"/leads?page={typed}"),
        client.get("/leads/999999999999999999999999"),
        client.get(f"/{typed}"),
        client.post("/login", data={"username": typed, "password": "x"}),
        client.post("/login", data={"username": typed * 20, "password": "x"}),
    ):
        assert response.status_code in (400, 401, 404)
        assert "priya" not in response.text and "999999999" not in response.text


def test_crash_reports_the_error_type_only(app, settings, login, db, monkeypatch, caplog):
    def boom(*_args):
        raise RuntimeError("call 910000000001 now")

    client = login("counsellor1")
    monkeypatch.setattr("app.access.viewed_last_hour", boom)
    response = client.get("/leads/1")
    assert response.status_code == 500
    assert "910000000001" not in response.text + caplog.text
    assert "RuntimeError" in caplog.text


def test_database_file_holds_no_plain_values(app, db, settings):
    content = Path(settings.database_url.removeprefix("sqlite:///")).read_bytes()
    assert [v for v in secrets_of(db, settings) if v.encode() in content] == []


def test_stored_hashes_match_however_the_value_is_typed(db, settings):
    protector = Protector(settings.encryption_key, settings.hash_key)
    first = db.leads()[0]
    assert first.phone_hash == protector.phone_hash("0-00000-00001")
    email = protector.decrypt(first.email_enc)
    assert first.email_hash == protector.email_hash(f"  {email.upper()} ")
