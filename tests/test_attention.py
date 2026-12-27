"""Needs attention: every rule, its reason in words, and who may see it."""
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from app import attention, clock, seed
from app.models import (Interaction, Lead, LeadDetail, OptOut, StageSince, StopFlag, User)
from app.web import create_app

from .conftest import add_device, listed_ids, office_client

NOW = datetime(2026, 12, 23, 10, 0)  # a Wednesday, 3:30 pm in India


@pytest.fixture
def wednesday(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: NOW)


def said(hours, channel="whatsapp", direction="in", body="Hello", status="received", kind="message"):
    return SimpleNamespace(channel=channel, direction=direction, body=body, status=status, kind=kind,
                           created_at=NOW - timedelta(hours=hours))


def call(hours, status="No answer"):
    return said(hours, "call", "out", "", status, "call")


def rules(items, stage="Contacted", flagged=False, since=None):
    items = sorted(items, key=lambda i: i.created_at, reverse=True)
    return [r["rule"] for r in attention.reasons(items, stage, flagged, since)]


# ---- the rules ----

@pytest.mark.parametrize("start,end,hours", [
    ((23, 4, 30), (23, 8, 30), 4),        # 10 am to 2 pm
    ((23, 13, 30), (24, 5, 30), 1),       # 7 pm to 11 am the next day
    ((26, 12, 30), (28, 5, 30), 2),       # Saturday 6 pm to Monday 11 am: not Sunday
    ((27, 4, 30), (27, 13, 0), 0),        # Sunday
])
def test_office_hours(start, end, hours):
    assert attention.office_hours(datetime(2026, 12, *start), datetime(2026, 12, *end)) == hours


def test_waiting_for_a_reply(wednesday):
    assert rules([said(5)]) == ["waiting"]
    assert rules([said(3)]) == []
    assert rules([said(5), said(1, direction="out", status="delivered")]) == []
    # Writing again does not restart the wait, and these are not replies.
    assert rules([said(5), said(1)]) == ["waiting"]
    assert rules([said(5), call(1)]) == ["waiting"]
    assert rules([said(5), said(1, "email", "out", status="not sent")]) == ["waiting"]
    assert rules([said(5), said(1, "email", "out", status="sent", kind="automatic")]) == ["waiting"]
    assert rules([said(5, "email", status="automatic reply")]) == []


def test_said_they_will_apply(wednesday):
    assert rules([call(73, "Will apply")]) == ["will_apply"]
    assert rules([call(71, "Will apply")]) == []
    assert rules([call(73, "Will apply")], "Applied") == []


@pytest.mark.parametrize("text,found", [
    ("What are the fees?", True), ("Hostel ki fees kitni hai", True), ("फीस कितनी है", True),
    ("शिष्यवृत्ती मिळेल का", True), ("Can I pay in installments?", True),
    ("I play football. Coffee?", False)])
def test_asked_about_money(wednesday, text, found):
    assert (rules([said(1, body=text)]) == ["money"]) == found
    assert rules([said(1, body=text), said(0.5, direction="out", status="sent")]) == []


def test_unanswered_calls_suggest_a_channel_they_used(wednesday):
    calls = [call(1), call(30), call(60)]
    assert rules(calls) == ["calls"] and rules(calls[:2]) == []
    assert rules([*calls[:2], call(40, "Counselled"), calls[2]]) == []
    text = attention.reasons([*calls, said(90, "sms")], "Contacted", False, None)
    assert next(r for r in text if r["rule"] == "calls")["short"].endswith(
        "Try SMS, they have used it")
    assert "Try a message instead" in attention.reasons(calls, "Contacted", False, None)[0]["short"]


def test_unpaid_and_quiet(wednesday):
    days = lambda n: NOW - timedelta(days=n)  # noqa: E731
    recent = [said(20, direction="out", status="delivered")]
    assert rules(recent, "Applied", since=days(7)) == ["unpaid"]
    assert rules(recent, "Applied", since=days(6)) == []
    old = [said(241, direction="out", status="delivered")]
    assert rules(old, "Counselled") == ["quiet"] and rules(old, "Contacted") == []
    assert rules([], "Counselled", since=days(11)) == ["quiet"]


def test_the_strongest_reason_comes_first(wednesday):
    found = rules([said(30, body="fees?"), call(100, "Will apply")], flagged=True)
    assert found == ["stop", "waiting", "will_apply", "money"]


# ---- on the screens ----

@pytest.fixture
def put(app):
    """put(lead, ...) replaces a student's conversation."""
    def _put(lead_id, *items, stage="Contacted", since=None):
        with app.state.sessions() as s:
            s.execute(delete(Interaction).where(Interaction.lead_id == lead_id))
            s.execute(update(Lead).where(Lead.id == lead_id).values(stage=stage))
            s.execute(update(LeadDetail).where(LeadDetail.lead_id == lead_id).values(age=19))
            if since:
                s.merge(StageSince(lead_id=lead_id, at=since))
            for days, channel, direction, status, body in items:
                s.add(Interaction(lead_id=lead_id, channel=channel, direction=direction, body=body,
                                  kind="message", status=status, simulated=True, from_hash="",
                                  created_at=clock.now() - timedelta(days=days)))
            s.commit()
    return _put


def section(page):
    return page.split("<h2>Needs attention</h2>")[1].split("students to contact</h2>")[0] \
        if "<h2>Needs attention</h2>" in page else ""


def find(app, username, lead_id=None):
    with app.state.sessions() as s:
        user = s.scalar(select(User).where(User.username == username))
        return attention.find(s, user, lead_id)


def test_today_shows_five_at_most_each_with_a_reason_and_one_action(login, put, app):
    for lead_id in (1, 7, 13, 19, 25, 31):
        put(lead_id, (5, "whatsapp", "in", "received", "What are the fees?"))
    page = section(login("counsellor1").get("/home").text)
    ids = listed_ids(page)
    assert len(set(ids)) == 5
    assert "Waiting for a reply, and 1 more" in page and "most urgent of" in page
    assert "%" not in page and "score" not in page.lower()


def test_names_there_are_logged_with_the_list(login, put, db):
    put(1, (5, "whatsapp", "in", "received", "Hello?"))
    ids = listed_ids(section(login("counsellor1").get("/home").text))
    logged = db.events("list.view")[-1].detail
    assert ids and set(map(str, ids)) <= set(logged.split("ids=")[1].split(","))


def test_names_there_are_hidden_at_the_hourly_limit(settings, app, put):
    put(1, (5, "whatsapp", "in", "received", "Hello?"))
    client = office_client(create_app(replace(settings, list_pages_per_hour=1)),
                           follow_redirects=False)
    client.post("/login", data={"username": "counsellor1", "password": settings.demo_password})
    client.get("/leads")
    page = client.get("/leads/1").text
    assert "names are hidden" in page and not section(page)


def test_the_student_page_says_why(login, put, app):
    put(1, (13, "whatsapp", "out", "delivered", "Hello"), stage="Counselled")
    client = login("counsellor1")
    assert "No contact either way for 13 days." in client.get("/leads/1").text
    client.post("/leads/1/contact", data={"channel": "whatsapp", "text": "", "template": "welcome"})
    client.post("/leads/1/contact", data={"channel": "sms", "text": "Hello again"})
    assert "No contact either way" not in client.get("/leads/1").text


def test_opted_out_and_closed_students_are_left_alone(app, put):
    for lead_id in (1, 7, 13):
        put(lead_id, (5, "whatsapp", "in", "received", "Hello?"),
            stage="Dropped" if lead_id == 7 else "Contacted")
    with app.state.sessions() as s:
        s.add(OptOut(lead_id=13, created_at=clock.now(), source="whatsapp"))
        s.commit()
    found = {x["id"] for x in find(app, "counsellor1")}
    assert 1 in found and not found & {7, 13}


def test_everyone_sees_only_their_own(app, put, login):
    for lead_id in (1, 2, 4):  # counsellors 1 and 2 are in team 1, 4 is in team 2
        put(lead_id, (5, "whatsapp", "in", "received", "Hello?"))
    owned = {x.id: (x.owner_id, x.team_id) for x in _leads(app)}
    for username, field in (("counsellor1", 0), ("lead1", 1)):
        with app.state.sessions() as s:
            me = s.scalar(select(User).where(User.username == username))
        mine = me.id if field == 0 else me.team_id
        ids = {x["id"] for x in find(app, username)}
        assert ids and all(owned[i][field] == mine for i in ids)
        assert set(listed_ids(login(username).get("/attention/waiting").text)) <= ids
    assert find(app, "counsellor1", 2) == []


def _leads(app):
    with app.state.sessions() as s:
        return s.scalars(select(Lead)).all()


def test_finding_pages_count_as_lists_and_refuse_unknown_rules(login, put, db, settings, app):
    put(1, (5, "whatsapp", "in", "received", "Hello?"))
    client = login("manager")
    page = client.get("/attention/waiting")
    assert page.status_code == 200 and 1 in listed_ids(page.text)
    detail = db.events("list.view")[-1].detail
    assert detail.startswith("page=attention-waiting ") and "ids=" in detail
    assert client.get("/attention/nothing").status_code == 404
    tight = office_client(create_app(replace(settings, list_pages_per_hour=1)),
                          follow_redirects=False)
    tight.post("/login", data={"username": "lead1", "password": settings.demo_password})
    assert [tight.get(f"/attention/{r}").status_code for r in ("waiting", "calls")] == [200, 429]


def test_findings_count_and_compare_only_large_groups(app, put):
    quiet = (13, "whatsapp", "out", "delivered", "Hello")
    for lead in _leads(app):  # start from a clean slate
        put(lead.id, (0.01, "whatsapp", "out", "delivered", "Hello"))
    for lead_id in (1, 7, 13, 2):
        put(lead_id, quiet, stage="Counselled")

    def findings():
        with app.state.sessions() as s:
            user = s.scalar(select(User).where(User.username == "manager"))
            return attention.findings(s, user, attention.find(s, user))
    assert findings() == [{
        "rule": "quiet", "count": 4, "extra": "3 are Asha Menon's.",
        "text": "4 students at Counselled or later have had no contact for 10 days."}]
    with app.state.sessions() as s:  # leave Asha with fewer than 20 open students
        asha = s.scalar(select(User.id).where(User.username == "counsellor1"))
        keep = [1, 7, 13]
        s.execute(update(Lead).where(Lead.owner_id == asha, Lead.id.not_in(keep))
                  .values(stage="Dropped"))
        s.commit()
    assert findings()[0]["extra"] == ""


def test_a_request_to_stop_is_always_the_first_finding(app, put):
    for lead_id in (1, 7, 13):
        put(lead_id, (5, "whatsapp", "in", "received", "fees?"))
    with app.state.sessions() as s:
        s.add(StopFlag(lead_id=2, created_at=clock.now()))
        s.commit()
        user = s.scalar(select(User).where(User.username == "manager"))
        out = attention.findings(s, user, attention.find(s, user))
    assert out[0]["rule"] == "stop" and len(out) <= attention.FINDINGS


# ---- the demo data ----

def test_the_seed_has_students_for_every_rule(settings):
    seed.seed(settings)
    app = create_app(settings)
    add_device(app)
    found = find(app, "manager")
    assert {w["rule"] for s in found for w in s["why"]} == set(attention.RULES)
    client = office_client(app, follow_redirects=False)
    client.post("/login", data={"username": "manager", "password": settings.demo_password})
    page = client.get("/home").text
    assert "This is the demo data" in page and listed_ids(page) == []  # no student names
