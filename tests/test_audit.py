"""Point 7: the audit log."""
import sqlite3

import pytest

from app import audit, verify_audit

from .conftest import office_client


def raw(settings, *statements):
    connection = sqlite3.connect(settings.database_url.removeprefix("sqlite:///"))
    with connection:
        for statement in statements:
            connection.execute(statement)
    connection.close()


def make_some_events(app, login):
    office_client(app).post("/login", data={"username": "manager", "password": "wrong"})
    client = login("counsellor1")
    client.get("/leads/1")
    client.get("/leads/2")  # belongs to counsellor2
    client.get("/leads/987654")
    client.post("/logout")


def test_logins_views_and_refusals_are_recorded_by_id(app, login, db):
    make_some_events(app, login)
    me, manager = db.user("counsellor1").id, db.user("manager").id
    got = [(e.action, e.actor_id, e.lead_id, e.detail.split(" ids=")[0]) for e in db.events()]
    assert got == [
        ("login.failed", manager, None, ""),
        ("login.success", me, None, ""),
        ("lead.view", me, 1, "device=1"),
        ("list.view", me, None, "page=home"),  # the queue beside the student
        ("lead.refused", me, 2, "not_permitted"),
        ("lead.refused", me, None, "not_found"),  # typed number is not stored
        ("logout", me, None, ""),
    ]


def test_typed_username_is_never_stored(app, db):
    office_client(app).post("/login", data={"username": "9876543210", "password": "x"})
    [event] = db.events("login.failed")
    assert event.actor_id is None and event.detail == ""


@pytest.mark.parametrize("statement", [
    "UPDATE audit_events SET lead_id = 5 WHERE id = 3",
    "DELETE FROM audit_events WHERE id = 3",
])
def test_database_refuses_to_change_the_log(app, login, settings, statement):
    make_some_events(app, login)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        raw(settings, statement)


def test_verify_command_passes_on_an_untouched_log(app, login, settings, capsys):
    make_some_events(app, login)
    assert verify_audit.main([], settings) == 0
    assert "OK: Chain intact: 7 events." in capsys.readouterr().out


@pytest.mark.parametrize("tamper,expected", [
    ("UPDATE audit_events SET lead_id = 5 WHERE id = 3", "Event 3 has been altered"),
    ("UPDATE audit_events SET actor_id = 1 WHERE id = 2", "Event 2 has been altered"),
    ("DELETE FROM audit_events WHERE id = 3", "Event 3 is missing"),
])
def test_verify_command_detects_tampering(app, login, settings, capsys, tamper, expected):
    make_some_events(app, login)
    # Someone with the database file can drop the triggers; the chain still tells.
    raw(settings, "DROP TRIGGER audit_no_update", "DROP TRIGGER audit_no_delete", tamper)
    assert verify_audit.main([], settings) == 1
    assert expected in capsys.readouterr().out


def test_cut_off_tail_is_caught_with_a_noted_head_hash(app, login, settings, db, capsys):
    make_some_events(app, login)
    head = db.events()[-1].hash
    raw(settings, "DROP TRIGGER audit_no_delete", "DELETE FROM audit_events WHERE id = 7")
    assert verify_audit.main(["--expect-head", head], settings) == 1
    assert "newer events were removed" in capsys.readouterr().out


def test_chain_cannot_be_recomputed_without_the_key(app, login):
    make_some_events(app, login)
    with app.state.sessions() as s:
        assert audit.verify(s, "some-other-key")[0] is False


def test_only_the_manager_can_read_the_log(login, db):
    for username in ("counsellor1", "lead1"):
        assert login(username).get("/audit").status_code == 403
    assert len(db.events("audit.refused")) == 2
    response = login("manager").get("/audit")
    assert response.status_code == 200
    assert "Chain intact" in response.text
