"""Too many wrong passwords lock a username or a computer for a while."""
import statistics
import time

import pytest

from app import lockout

from .conftest import PASSWORD, add_device, gateway_headers, office_client


def attempt(client, username, password="wrong password"):
    return client.post("/login", data={"username": username, "password": password})


def fail(client, username, times):
    return [attempt(client, username).status_code for _ in range(times)]


def test_five_wrong_passwords_lock_the_username(app, db, later):
    client = office_client(app, follow_redirects=False)
    assert fail(client, "counsellor1", 5) == [401] * 4 + [429]
    right = attempt(client, "counsellor1", PASSWORD)
    assert right.status_code == 429 and "Too many wrong passwords" in right.text
    assert attempt(client, "counsellor2", PASSWORD).status_code == 303  # others are not affected
    later(minutes=16)
    assert attempt(client, "counsellor1", PASSWORD).status_code == 303
    assert [e.detail for e in db.events("login.locked")] == ["username"]
    assert len(db.events("login.refused")) == 1


def test_a_right_password_starts_the_count_again(app):
    client = office_client(app, follow_redirects=False)
    for _ in range(3):
        assert fail(client, "counsellor1", 4) == [401] * 4
        assert attempt(client, "counsellor1", PASSWORD).status_code == 303
        with app.state.sessions() as s:
            lockout.clear_device(s, 1)
            s.commit()


def test_unknown_usernames_look_the_same(app, db):
    real, unknown = (office_client(app), office_client(app))
    for _ in range(6):
        a, b = attempt(real, "counsellor1"), attempt(unknown, "98765 43210")
        assert (a.status_code, a.text) == (b.status_code, b.text)
    assert "98765" not in "".join(e.detail for e in db.events())
    assert db.events("login.locked")[1].actor_id is None


def test_answers_take_about_as_long(app):
    client = office_client(app)
    fail(client, "counsellor1", 5)  # locked from here on

    def typical(username):
        times = []
        for _ in range(7):
            start = time.perf_counter()
            attempt(client, username)
            times.append(time.perf_counter() - start)
        return statistics.median(times)
    assert 0.4 < typical("counsellor1") / typical("nobody-here") < 2.5


def test_one_computer_trying_many_usernames(app, login, db):
    client = office_client(app, follow_redirects=False)
    codes = [attempt(client, f"guess{n}").status_code for n in range(15)]
    assert codes == [401] * 14 + [429]
    assert attempt(client, "counsellor1", PASSWORD).status_code == 429
    add_device(app, "b" * 64, "other-pc")
    other = office_client(app, gateway_headers("b" * 64), follow_redirects=False)
    assert attempt(other, "manager", PASSWORD).status_code == 303
    assert "sign-in locked until" in other.get("/devices").text
    other.post("/devices/1/lift-lock")
    assert attempt(client, "counsellor1", PASSWORD).status_code == 303
    assert db.events("login.locked")[0].detail == "device=1"


def test_manager_lifts_a_lock(app, login, db):
    client, manager = office_client(app, follow_redirects=False), login("manager")
    fail(client, "counsellor1", 5)
    person = db.user("counsellor1").id
    assert "Locked until" in manager.get("/staff").text
    page = manager.post(f"/staff/{person}", data={"action": "lift_lock"}).text
    assert "can sign in again" in page and "Locked until" not in page
    assert attempt(client, "counsellor1", PASSWORD).status_code == 303


def test_only_the_manager_lifts_locks(app, login, db):
    client = login("lead1")
    assert client.post("/devices/1/lift-lock").status_code == 403
    assert client.post("/staff/4", data={"action": "lift_lock"}).status_code == 403
    assert db.events("login.lock_lifted") == []


def test_way_back_in_for_the_manager(app, settings, capsys):
    client = office_client(app, follow_redirects=False)
    fail(client, "manager", 5)
    assert lockout.main(["nobody"], settings) == 1
    assert lockout.main(["manager"], settings) == 0
    assert attempt(client, "manager", PASSWORD).status_code == 303
    lockout.main(["manager", "--new-password"], settings)
    new = capsys.readouterr().out.split("One-time password: ")[1].split()[0]
    response = attempt(client, "manager", new)
    assert response.status_code == 303 and client.get("/home").headers["location"] == "/password"


def test_guessing_on_the_password_page_locks_too(login):
    client = login("counsellor1")
    data = {"current": "no", "new": "a brand new one", "again": "a brand new one"}
    for _ in range(5):
        client.post("/password", data=data)
    page = client.post("/password", data=data | {"current": PASSWORD})
    assert page.status_code == 400 and "Too many wrong passwords" in page.text


@pytest.mark.parametrize("name,value", [("login_tries", 2)])
def test_the_limits_are_settings(app, settings, name, value):
    from dataclasses import replace

    from app.web import create_app
    app = create_app(replace(settings, **{name: value}))
    assert fail(office_client(app), "counsellor1", 2) == [401, 429]
