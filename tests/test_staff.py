"""Staff accounts: who may add people, one-time passwords, and switching off."""
import re

import pytest
from sqlalchemy import select

from app import new_office, workflow
from app.models import Lead, Team, User
from app.web import create_app

from .conftest import PASSWORD, office_client

OWN = "correct horse battery"


@pytest.fixture
def sign_in(app):
    def _sign_in(username, password, app=app):
        client = office_client(app, follow_redirects=False)
        return client, client.post("/login", data={"username": username, "password": password})
    return _sign_in


def add(client, **change):
    form = {"full_name": "Neha Joshi", "username": "neha", "role": "counsellor",
            "team": "Team North"} | change
    return client.post("/staff", data=form)


def one_time(page):
    return re.search(r"one-time password <code>([^<]+)</code>", page.text).group(1)


def test_only_the_manager_manages_staff(login, db):
    for username in ("counsellor1", "lead1"):
        client = login(username)
        assert client.get("/staff").status_code == 403
        assert add(client, role="manager").status_code == 403
        assert client.post("/staff/4", data={"action": "reset"}).status_code == 403
        assert 'href="/staff"' not in client.get("/home").text
    assert db.user("neha") is None and len(db.events("staff.refused")) == 6


def test_new_person_must_choose_a_password_first(login, sign_in, db):
    password = one_time(add(login("manager")))
    client, response = sign_in("neha", password)
    assert response.status_code == 303
    for path in ("/home", "/leads", "/leads/1", "/watermark.svg"):
        assert client.get(path).headers["location"] == "/password"
    assert client.get("/queue", headers={"HX-Request": "true"}).headers["hx-redirect"] == "/password"
    page = client.get("/password").text
    assert "Choose your own password" in page and "Neha Joshi, counsellor" in page
    done = client.post("/password", data={"current": password, "new": OWN, "again": OWN})
    assert done.headers["location"] == "/password?done=1"
    assert client.get("/home").status_code == 200
    assert sign_in("neha", password)[1].status_code == 401
    assert sign_in("neha", OWN)[1].status_code == 303
    assert password not in "".join(e.detail for e in db.events())
    assert [e.detail for e in db.events("staff.added")] == [f"user={db.user('neha').id} role=counsellor"]


def test_role_decides_what_a_new_person_sees(login, sign_in):
    manager = login("manager")
    for role, home, denied in (("counsellor", "Nobody is waiting", "/audit"),
                               ("team_lead", "Team South: ", "/staff"),
                               ("manager", "of 300 students", None)):
        name = "new-" + role.replace("_", "")
        password = one_time(add(manager, username=name, role=role, team="Team South"))
        client, _ = sign_in(name, password)
        client.post("/password", data={"current": password, "new": OWN, "again": OWN})
        assert home in client.get("/home").text
        assert client.get(denied or "/audit").status_code == (403 if denied else 200)


@pytest.mark.parametrize("change", [
    {"username": "manager"}, {"username": "MANAGER "}, {"username": "9876543210"},
    {"username": "a9876543210"}, {"username": "a b"}, {"full_name": " "}, {"role": "admin"},
    {"team": ""}])
def test_bad_new_people_are_refused(login, app, change):
    response = add(login("manager"), **change)
    assert response.status_code == 409 and "Nothing was changed" in response.text
    assert "9876543210" not in response.text
    with app.state.sessions() as s:
        assert len(s.scalars(select(User)).all()) == 9


def test_a_new_team_is_made_once(login, app):
    client = login("manager")
    add(client, team="Evening team")
    add(client, team="evening TEAM", username="omkar")
    with app.state.sessions() as s:
        assert list(s.scalars(select(Team.name))) == ["Team North", "Team South", "Evening team"]
    assert "Evening team" in client.get("/home").text


@pytest.mark.parametrize("form", [
    {"current": "wrong"}, {"again": "something else"}, {"new": "short", "again": "short"},
    {"new": PASSWORD, "again": PASSWORD}, {"new": "counsellor1-pass", "again": "counsellor1-pass"}])
def test_bad_password_changes_are_refused(login, sign_in, form):
    client = login("counsellor1")
    assert client.post("/password", data={"current": PASSWORD, "new": OWN, "again": OWN} | form
                       ).status_code == 400
    assert sign_in("counsellor1", PASSWORD)[1].status_code == 303


def test_changing_a_password_signs_out_other_computers(login):
    here, other = login("counsellor1"), login("counsellor1")
    here.post("/password", data={"current": PASSWORD, "new": OWN, "again": OWN})
    assert here.get("/home").status_code == 200
    assert other.get("/home").headers["location"] == "/login"


def test_reset_signs_out_and_replaces_the_password(login, sign_in, db):
    person = login("counsellor1")
    new = one_time(login("manager").post(f"/staff/{db.user('counsellor1').id}", data={"action": "reset"}))
    assert person.get("/home").headers["location"] == "/login"
    assert sign_in("counsellor1", PASSWORD)[1].status_code == 401
    assert sign_in("counsellor1", new)[1].status_code == 303


def test_switching_off_moves_students_and_locks_out(login, sign_in, app, db):
    person, manager, me = login("counsellor1"), login("manager"), db.user("counsellor1")
    boss = db.user("manager")
    page = manager.post(f"/staff/{me.id}", data={"action": "off"}).text
    assert "50 students moved to the rest of the team" in page
    assert person.get("/home").headers["location"] == "/login"
    wrong = sign_in("counsellor1", PASSWORD)[1]
    assert wrong.status_code == 401 and "Wrong username or password" in wrong.text
    with app.state.sessions() as s:
        assert not s.scalars(select(Lead).where(Lead.owner_id == me.id)).all()
        assert len(s.scalars(select(Lead).where(Lead.team_id == me.team_id)).all()) == 150
        assert me.id not in [c.id for c in workflow.counsellors(s, boss)]
        s.commit()
    assert login("lead1").get("/home").status_code == 200
    again = one_time(manager.post(f"/staff/{me.id}", data={"action": "on"}))
    assert sign_in("counsellor1", again)[1].status_code == 303


def test_last_counsellor_of_a_team_keeps_the_students(login, app, db):
    manager = login("manager")
    codes = [manager.post(f"/staff/{db.user(f'counsellor{n}').id}", data={"action": "off"}).status_code
             for n in (1, 2, 3)]
    assert codes == [200, 200, 409]
    assert login("counsellor3").get("/home").status_code == 200  # the refusal undid everything


def test_managers_cannot_lock_themselves_out(login, db):
    client = login("manager")
    for action in ("off", "reset"):
        assert client.post(f"/staff/{db.user('manager').id}", data={"action": action}).status_code == 409
    assert client.get("/home").status_code == 200


# ---- starting with your own people ----

def test_new_office_is_empty_and_keeps_devices(app, settings, sign_in, tmp_path):
    backup, kept = new_office.start(settings, "Priya Sharma", "Priya", OWN)
    assert backup.exists() and kept == 1
    fresh = create_app(settings)
    client, response = sign_in("priya", OWN, fresh)
    assert response.status_code == 303
    for path in ("/home", "/leads", "/pipeline", "/staff", "/devices", "/audit", "/review", "/walkin"):
        assert client.get(path).status_code == 200, path
    assert "Chain intact" in client.get("/audit").text
    assert sign_in("manager", PASSWORD, fresh)[1].status_code == 401
    walkin = {"name": "Asha Test", "phone": "00000 99999", "age": "19", "text": "fees"}
    client.post("/walkin", data=walkin)  # no counsellor yet, so it waits
    assert "1 message to sort" in client.get("/review").text
    add(client, team="Admissions")
    client.post("/review/1", data={"action": "new", "owner_id": "0"})
    assert "Asha Test" in client.get("/leads").text


@pytest.mark.parametrize("who", [("", "priya", OWN), ("Priya", "x", OWN), ("Priya", "priya", "short")])
def test_refused_new_office_loses_nothing(app, settings, login, who):
    with pytest.raises(workflow.Refused):
        new_office.start(settings, *who)
    assert "of 300 students" in login("manager").get("/home").text


def test_own_course_list(settings, monkeypatch, app):
    from dataclasses import replace
    page = office_client(create_app(replace(settings, courses=("Nursing", "Law"))), follow_redirects=False)
    page.post("/login", data={"username": "manager", "password": PASSWORD})
    assert "<option>Nursing</option>" in page.get("/walkin").text
