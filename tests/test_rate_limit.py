"""Point 6: 30 different lead records per user per hour."""
from dataclasses import replace

from fastapi.testclient import TestClient

from app.web import create_app

from .conftest import PASSWORD


def test_31st_different_lead_is_refused_and_logged(login, db):
    client = login("manager")
    for lead_id in range(1, 31):
        assert client.get(f"/leads/{lead_id}").status_code == 200

    response = client.get("/leads/31")
    assert response.status_code == 429
    assert "Phone" not in response.text
    refusal = db.events("lead.refused")[-1]
    assert (refusal.lead_id, refusal.detail) == (31, "rate_limit")
    assert refusal.actor_id == db.user("manager").id


def test_reopening_a_lead_does_not_use_up_the_limit(login):
    client = login("manager")
    for _ in range(40):
        assert client.get("/leads/1").status_code == 200
    for lead_id in range(2, 31):
        assert client.get(f"/leads/{lead_id}").status_code == 200
    assert client.get("/leads/1").status_code == 200
    assert client.get("/leads/31").status_code == 429


def test_limit_is_per_user_and_survives_logging_in_again(login):
    first = login("manager")
    for lead_id in range(1, 31):
        first.get(f"/leads/{lead_id}")
    assert login("manager").get("/leads/31").status_code == 429
    assert login("lead1").get("/leads/1").status_code == 200


def test_limit_lifts_after_an_hour(login, later):
    client = login("manager")
    for lead_id in range(1, 31):
        client.get(f"/leads/{lead_id}")
    later(minutes=61)
    assert login("manager").get("/leads/31").status_code == 200


def test_limit_is_configurable(app, settings):
    small = create_app(replace(settings, view_limit_per_hour=2))
    client = TestClient(small)
    client.post("/login", data={"username": "manager", "password": PASSWORD})
    assert [client.get(f"/leads/{n}").status_code for n in (1, 2, 3)] == [200, 200, 429]


def test_parallel_requests_cannot_beat_the_limit(app, login):
    from concurrent.futures import ThreadPoolExecutor

    cookies = dict(login("manager").cookies)

    def open_lead(lead_id):
        return TestClient(app, cookies=cookies).get(f"/leads/{lead_id}").status_code

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(open_lead, range(1, 46)))
    assert codes.count(200) == 30
    assert codes.count(429) == 15
