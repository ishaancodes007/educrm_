"""Point 4: who can see which leads."""
import pytest
from fastapi.testclient import TestClient

from .conftest import listed_ids


def all_listed(client):
    ids, page = [], 1
    while True:
        batch = listed_ids(client.get(f"/leads?page={page}").text)
        if not batch:
            return ids
        ids += batch
        page += 1


@pytest.mark.parametrize("username", ["counsellor1", "counsellor4", "lead1", "lead2", "manager"])
def test_list_shows_exactly_the_permitted_leads(login, db, username):
    user = db.user(username)
    expected = [
        lead.id for lead in db.leads()
        if user.role == "manager"
        or (user.role == "team_lead" and lead.team_id == user.team_id)
        or lead.owner_id == user.id
    ]
    assert all_listed(login(username)) == expected
    assert len(expected) == {"counsellor": 50, "team_lead": 150, "manager": 300}[user.role]


@pytest.mark.parametrize("username,forbidden_owner", [
    ("counsellor1", "counsellor2"),  # same team, someone else's lead
    ("counsellor1", "counsellor4"),  # other team
    ("lead1", "counsellor4"),
    ("lead2", "counsellor1"),
])
def test_direct_url_to_another_lead_is_refused(login, db, username, forbidden_owner):
    owner = db.user(forbidden_owner)
    lead = next(lead for lead in db.leads() if lead.owner_id == owner.id)
    response = login(username).get(f"/leads/{lead.id}")
    assert response.status_code == 404
    assert lead.full_name not in response.text


def test_forbidden_and_missing_leads_look_the_same(login, db):
    client = login("counsellor1")
    other = next(x for x in db.leads() if x.owner_id != db.user("counsellor1").id)
    assert client.get(f"/leads/{other.id}").text == client.get("/leads/999999").text


@pytest.mark.parametrize("path", ["/leads", "/leads/1", "/audit", "/"])
def test_nothing_without_login(app, path):
    response = TestClient(app).get(path, follow_redirects=True)
    assert response.url.path == "/login"


def test_logout_ends_the_session_on_the_server(login):
    client = login("counsellor1")
    stolen = dict(client.cookies)
    assert client.post("/logout").status_code == 303
    client.cookies.update(stolen)
    assert client.get("/leads").headers["location"] == "/login"


def test_session_times_out_when_idle(login, later, db):
    client = login("counsellor1")
    later(minutes=16)
    assert client.get("/leads").headers["location"] == "/login"
    assert db.events("session.expired")


def test_session_has_a_maximum_age(login, later):
    client = login("counsellor1")
    for step in range(1, 50):  # stays active, but not forever
        later(minutes=14 * step)
        if client.get("/leads").status_code == 303:
            break
    assert 14 * step > 8 * 60 >= 14 * (step - 1)


def test_htmx_request_after_timeout_redirects_the_whole_page(login, later):
    client = login("counsellor1")
    later(minutes=16)
    response = client.get("/leads?page=2", headers={"HX-Request": "true"})
    assert response.headers["hx-redirect"] == "/login"


def test_cross_site_post_is_refused(app):
    response = TestClient(app).post(
        "/login", data={"username": "manager", "password": "x"},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403


@pytest.mark.parametrize("path", ["/export", "/leads/export", "/leads.csv", "/docs", "/openapi.json"])
def test_there_is_no_export(login, path):
    assert login("manager").get(path).status_code in (400, 404)
