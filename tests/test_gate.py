"""Stage 2: the office gate, device register and list cap."""
from dataclasses import replace

import pytest

from app import devices, gate
from app.web import create_app

from .conftest import (FINGERPRINT, PASSWORD, add_device, gateway_headers,
                       listed_ids, office_client)


def assert_refused(response, reason, db):
    assert response.status_code == 403
    assert gate.REASONS[reason] in response.text
    assert listed_ids(response.text) == []
    assert not any(lead.full_name in response.text for lead in db.leads())


@pytest.mark.parametrize("headers,reason", [
    (gateway_headers(fingerprint=""), "no_certificate"),
    (gateway_headers(fingerprint=gate.NO_CERTIFICATE), "no_certificate"),
    (gateway_headers(fingerprint="{http.request.tls.client.fingerprint}"), "no_certificate"),
    (gateway_headers(fingerprint="b" * 64), "unknown_device"),
    (gateway_headers(ip="192.168.1.50"), "ip_not_allowed"),
    (gateway_headers(ip=""), "ip_not_allowed"),
    (gateway_headers(ip="not-an-ip"), "ip_not_allowed"),
    ({}, "no_gateway"),
    (gateway_headers(secret="guess"), "no_gateway"),  # forged by a direct caller
])
@pytest.mark.parametrize("path", ["/login", "/leads", "/leads/1", "/audit", "/devices",
                                  "/static/htmx.min.js", "/nothing"])
def test_refused_everywhere(app, db, headers, reason, path):
    assert_refused(office_client(app, headers).get(path), reason, db)
    assert db.events("gate.refused")[-1].detail.startswith(reason)


def test_a_logged_in_session_is_no_use_without_the_device(app, login, db):
    client = login("manager")
    stolen = dict(client.cookies)
    thief = office_client(app, gateway_headers(fingerprint=""), cookies=stolen)
    assert_refused(thief.get("/leads/1"), "no_certificate", db)
    assert db.events("lead.view") == []


def test_cannot_log_in_without_the_device(app, db):
    client = office_client(app, gateway_headers(fingerprint=""))
    response = client.post("/login", data={"username": "manager", "password": PASSWORD})
    assert_refused(response, "no_certificate", db)
    assert "set-cookie" not in response.headers
    assert db.events("login.success") == []


def test_x_forwarded_for_is_ignored(app):
    headers = gateway_headers(ip="10.9.9.9") | {"X-Forwarded-For": "127.0.0.1"}
    assert office_client(app, headers).get("/login").status_code == 403


def test_allowlist_accepts_ranges_and_mapped_addresses(app, settings):
    office = create_app(replace(settings, allowed_ips="192.168.1.0/24"))
    def status(ip):
        return office_client(office, gateway_headers(ip=ip)).get("/login").status_code
    assert status("192.168.1.77") == 200
    assert status("::ffff:192.168.1.77") == 200
    assert status("192.168.2.1") == 403
    assert status("127.0.0.1") == 403  # removed from the list


def test_app_without_a_proxy_secret_refuses_everyone(app, settings):
    closed = create_app(replace(settings, proxy_secret=""))
    assert office_client(closed, gateway_headers(secret="")).get("/login").status_code == 403


def test_repeated_refusals_are_logged_once_a_minute(app, db, later):
    client = office_client(app, gateway_headers(fingerprint=""))
    for _ in range(5):
        client.get("/login")
    assert len(db.events("gate.refused")) == 1
    later(seconds=61)
    client.get("/login")
    assert len(db.events("gate.refused")) == 2


def test_manager_revokes_a_device_and_it_is_refused_at_once(app, login, db):
    other_id = add_device(app, "c" * 64, "front-desk")
    desk = office_client(app, gateway_headers("c" * 64), follow_redirects=False)
    desk.post("/login", data={"username": "counsellor1", "password": PASSWORD})
    assert desk.get("/leads").status_code == 200

    manager = login("manager")
    assert "front-desk" in manager.get("/devices").text
    assert manager.post(f"/devices/{other_id}/revoke").status_code == 303

    assert_refused(desk.get("/leads"), "revoked_device", db)
    htmx = desk.get("/leads?page=2", headers={"HX-Request": "true"})
    assert htmx.headers["hx-refresh"] == "true"
    [revoked] = db.events("device.revoked")
    assert (revoked.actor_id, revoked.detail) == (db.user("manager").id, f"device={other_id}")
    assert manager.get("/leads").status_code == 200  # other devices unaffected


@pytest.mark.parametrize("username", ["counsellor1", "lead1"])
def test_only_the_manager_manages_devices(login, db, username):
    client = login(username)
    assert client.get("/devices").status_code == 403
    assert client.post("/devices/1/revoke").status_code == 403
    assert login("manager").get("/leads").status_code == 200  # device 1 still works
    assert len(db.events("devices.refused")) == 2


def test_command_line_restores_access(app, login, db, settings, capsys):
    client = login("manager")
    assert client.post("/devices/1/revoke").status_code == 303
    assert client.get("/leads").status_code == 403
    assert devices.main(["restore", "1"], settings) == 0
    assert client.get("/leads").status_code == 200
    devices.main(["list"], settings)
    assert "test-laptop" in capsys.readouterr().out
    assert db.events("device.restored")


# ---- list page cap ----

@pytest.fixture
def capped(app, settings):
    """A manager on an app that allows 3 different list pages an hour."""
    client = office_client(create_app(replace(settings, list_pages_per_hour=3)),
                           follow_redirects=False)
    client.post("/login", data={"username": "manager", "password": PASSWORD})
    return client


def test_list_pages_are_capped_and_the_refusal_logged(capped, db):
    for number in (1, 2, 3):
        assert capped.get(f"/leads?page={number}").status_code == 200
    response = capped.get("/leads?page=4")
    assert response.status_code == 429
    assert listed_ids(response.text) == []
    refusal = db.events("list.refused")[-1]
    assert (refusal.actor_id, refusal.detail) == (db.user("manager").id, "page=4 rate_limit")


def test_seen_pages_and_empty_pages_stay_free(capped):
    for _ in range(10):
        assert capped.get("/leads").status_code == 200
    assert capped.get("/leads?page=999").status_code == 200  # empty
    for number in (2, 3, 1, 2):
        assert capped.get(f"/leads?page={number}").status_code == 200
    assert capped.get("/leads?page=4").status_code == 429


def test_htmx_shows_the_cap_message_in_place(capped):
    for number in (1, 2, 3):
        capped.get(f"/leads?page={number}")
    response = capped.get("/leads?page=4", headers={"HX-Request": "true"})
    assert response.status_code == 429
    assert response.text.lstrip().startswith('<div id="lead-table">')
    assert "3 different list pages" in response.text


def test_list_cap_lifts_after_an_hour(capped, later):
    for number in (1, 2, 3):
        capped.get(f"/leads?page={number}")
    later(minutes=61)
    capped.post("/login", data={"username": "manager", "password": PASSWORD})
    assert capped.get("/leads?page=4").status_code == 200


def test_default_cap(settings):
    assert type(settings).list_pages_per_hour == 8
