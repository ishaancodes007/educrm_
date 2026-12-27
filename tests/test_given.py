"""Promises: who may agree to one, and how it is marked until then."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import clock, words
from app.models import GivenPromise

GOOD = {"kind": "discount", "text": "Sibling discount", "amount": "20,000"}


def make(client, lead_id=1, **changes):
    data = GOOD | {"ends": str(clock.today() + timedelta(days=10))} | changes
    return client.post(f"/leads/{lead_id}/promises", data=data)


def rows(app):
    with app.state.sessions() as s:
        return s.scalars(select(GivenPromise)).all()


def test_a_discount_waits_for_the_team_lead(app, login, db):
    counsellor, lead = login("counsellor1"), login("lead1")
    assert make(counsellor).status_code == 303
    page = counsellor.get("/leads/1").text
    assert "₹20,000" in page and "Not approved" in page and "Approve promise" not in page
    assert "waits for your decision" in lead.get("/notifications").text
    assert "Sibling discount" in lead.get("/promises").text and "Promises to decide: 1" in lead.get("/home").text
    assert "Approve promise" in lead.get("/leads/1").text
    assert lead.post("/leads/1/promises/1", data={"answer": "approved"}).status_code == 303
    page = counsellor.get("/notifications").text
    assert "was approved" in page
    assert "Approved" in counsellor.get("/leads/1").text and rows(app)[0].state == "approved"
    log = [e for e in db.events() if e.action.startswith("promise.")]
    assert [e.action for e in log] == ["promise.made", "promise.approved"]
    assert "Sibling" not in " ".join(e.detail for e in log)


@pytest.mark.parametrize("who,status", [("counsellor1", 409), ("counsellor2", 404), ("lead2", 404),
                                        ("lead1", 303), ("manager", 303)])
def test_who_may_decide(app, login, who, status):
    make(login("counsellor1"))
    assert login(who).post("/leads/1/promises/1", data={"answer": "approved"}).status_code == status
    assert rows(app)[0].state == ("approved" if status == 303 else "waiting")


def test_nobody_approves_their_own(app, login):
    lead = login("lead1")
    make(lead)
    assert lead.post("/leads/1/promises/1", data={"answer": "approved"}).status_code == 409
    assert "waits for your decision" in login("manager").get("/notifications").text
    assert login("manager").post("/leads/1/promises/1", data={"answer": "refused"}).status_code == 303
    assert "Refused, not approved" in lead.get("/leads/1").text


def test_decided_once_and_only_on_its_own_student(app, login):
    make(login("counsellor1"))
    lead = login("lead1")
    assert lead.post("/leads/2/promises/1", data={"answer": "approved"}).status_code == 409
    assert lead.post("/leads/1/promises/1", data={"answer": "refused"}).status_code == 303
    assert lead.post("/leads/1/promises/1", data={"answer": "approved"}).status_code == 409
    assert rows(app)[0].state == "refused"


def test_an_ended_promise_cannot_be_approved(app, login, later):
    make(login("counsellor1"))
    later(days=11)
    assert login("lead1").post("/leads/1/promises/1", data={"answer": "approved"}).status_code == 409


def test_a_discount_cannot_hide_under_something_else(app, login):
    client = login("counsellor1")
    make(client, kind="other", text="I will send the hostel photos", amount="")
    make(client, kind="other", text="Flat 10% off for early payment", amount="5000")
    assert [p.state for p in rows(app)] == ["none", "waiting"]


@pytest.mark.parametrize("change", [
    {"amount": ""}, {"amount": "-5"}, {"amount": "abc"}, {"amount": "99999999"}, {"amount": "0"},
    {"text": " "}, {"kind": "gift"}, {"ends": ""}, {"ends": "2020-01-01"}, {"ends": "2099-01-01"}])
def test_bad_promises_are_refused(app, login, change):
    assert make(login("counsellor1"), **change).status_code in (400, 409, 422)
    assert rows(app) == []


def test_contacts_are_removed(app, login):
    client = login("counsellor1")
    make(client, text="Discount, ask 98765 43210")
    assert "98765" not in rows(app)[0].text and "98765" not in client.get("/leads/1").text


def test_the_list_is_for_team_leads(login, db):
    assert login("counsellor1").get("/promises").status_code == 403
    assert db.events("promises.refused")


@pytest.mark.parametrize("n,text", [(500, "500"), (20000, "20,000"), (110000, "1,10,000"), (12345678, "1,23,45,678")])
def test_indian_grouping(n, text):
    assert words.rupees(n) == text
