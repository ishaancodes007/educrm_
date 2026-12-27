"""Stage 5: the queue, live updates, finding students, and what the screens show."""
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import clock, gate_page, seed, workflow
from app.models import Interaction, Lead, LeadDetail
from app.web import create_app

from .conftest import PASSWORD, add_device, gateway_headers, listed_ids, office_client
from .test_channels import contact, simulate
from .test_masking import assert_clean, secrets_of


@pytest.fixture
def full(settings):
    """A database with the demo conversations."""
    seed.seed(settings)
    app = create_app(settings)
    add_device(app)

    def login(username):
        client = office_client(app, follow_redirects=False)
        client.post("/login", data={"username": username, "password": PASSWORD})
        return client
    return app, login


def poll_url(page, kind):
    return re.search(rf'hx-get="(/{kind}[^"]*)"', page).group(1).replace("&amp;", "&")


# ---- the demo data ----

def test_demo_data_is_masked_on_every_screen(full, settings):
    app, login = full
    with app.state.sessions() as s:
        class Db:
            def leads(self):
                return s.scalars(select(Lead)).all()
        values = secrets_of(Db(), settings) - {""}  # one student has no email
        s.commit()
    pages = ["/home", "/pipeline", "/leads", "/leads/1", "/leads/13", "/leads/19", "/walkin",
             "/simulator", "/review", "/devices", "/audit"]
    for username in ("counsellor1", "lead1", "manager"):
        client = login(username)
        everything = "".join(client.get(path).text for path in pages)
        everything += client.post("/find", data={"name": "ro"}).text
        assert_clean(everything, values)
        assert "example" not in re.sub(r"\w•••@mail\.example", "", everything)


def test_the_numbers_agree_across_pages(full):
    app, login = full
    with app.state.sessions() as s:
        stages = list(s.scalars(select(Lead.stage)))
        late = len(s.scalars(select(LeadDetail).where(LeadDetail.next_on < clock.today())).all())
        s.commit()
    page = login("manager").get("/home").text
    enrolled = stages.count("Enrolled")
    assert f"{enrolled} of 300 students have enrolled" in page
    assert page.count('<td class="n">300</td>') == 2  # the source table and the team table
    teams = [int(re.search(r"(\d+) late</h1>", login(u).get("/home").text).group(1))
             for u in ("lead1", "lead2")]
    assert sum(teams) == late and f'<td class="n red">{late}</td>' in page
    assert "Not recorded" not in page  # every student has a source


def test_demo_queue_opens_on_the_latest_student(full):
    page = full[1]("counsellor1").get("/home").text
    assert re.search(r'aria-current="true">\s*<span class="margin">2 days late', page)
    assert "<h1>Rohit Kulkarni</h1>" in page and "माझे वडील" in page
    assert "Free-text replies close" in page  # they wrote on WhatsApp today


# ---- the queue ----

def test_opening_the_next_student_counts_like_any_view(login, db):
    client = login("counsellor1")
    first = listed_ids(client.get("/home").text)[0]
    assert db.events("lead.view")[-1].lead_id == first
    assert db.events("list.view")[-1].detail.startswith("page=home ids=")


def test_queue_calls_use_the_same_checks(login, db):
    client = login("counsellor1")
    page = client.get("/home").text
    other = listed_ids(page)[1]
    assert f'action="/leads/{other}/contact"' in page
    assert contact(client, other, "call").status_code == 303
    assert "How did the call go?" in client.get(f"/leads/{other}").text
    assert contact(client, 2, "call").status_code == 404  # somebody else's student


def test_a_new_message_updates_the_open_page_and_the_queue(login, db):
    client, team_lead = login("counsellor1"), login("lead1")
    page = client.get("/leads/1").text
    updates, queue = poll_url(page, "leads/1/updates"), poll_url(page, "queue")
    assert client.get(updates).status_code == 204 and client.get(queue).status_code == 204
    views = len(db.events("lead.view"))

    simulate(team_lead, "whatsapp", 1, text="just arrived")
    fresh = client.get(updates)
    assert fresh.status_code == 200 and "just arrived" in fresh.text
    assert re.search(r'class="row in fresh"', fresh.text)
    assert 'id="composer"' in fresh.text and "Free-text replies close" in fresh.text
    assert len(db.events("lead.view")) == views + 2  # the simulator's, and this one
    assert "Wrote on WhatsApp" in client.get(queue).text
    assert client.get(poll_url(fresh.text, "leads/1/updates")).status_code == 204


def test_polling_shows_nothing_to_others_and_stops(login):
    assert login("counsellor2").get("/leads/1/updates").status_code == 286
    assert login("counsellor2").get("/leads/1/updates").text == ""
    assert login("manager").get("/queue").status_code == 204


def test_polling_does_not_keep_a_session_alive(login, later):
    client = login("counsellor1")
    client.get("/leads/1")
    for minutes in (5, 10, 14):
        later(minutes=minutes)
        assert client.get("/leads/1/updates?after=0").status_code in (204, 286)
    later(minutes=16)
    assert client.get("/leads/1/updates", headers={"HX-Request": "true"}).status_code == 401


# ---- ending a call ----

def test_outcome_note_stage_and_date_are_saved_together(app, login):
    client = login("counsellor1")
    contact(client, 1, "call")
    due = clock.today() + timedelta(days=9)
    response = client.post("/leads/1/outcome", data={
        "outcome": "counselled", "note": "Father is on 98765 43210", "stage": "Applied", "next_on": due})
    assert response.headers["location"] == "/leads/1?done=outcome"
    with app.state.sessions() as s:
        [call] = s.scalars(select(Interaction)).all()
        assert (call.status, call.body) == ("Counselled", "Father is on [phone removed]")
        assert s.get(Lead, 1).stage == "Applied" and s.get(LeadDetail, 1).next_on == due
        s.commit()
    assert "Call saved." in client.get("/leads/1?done=outcome").text


def test_a_refused_outcome_saves_nothing(app, login):
    client = login("counsellor1")
    contact(client, 1, "call")
    bad = {"outcome": "counselled", "note": "x", "next_on": "2020-01-01"}
    assert client.post("/leads/1/outcome", data=bad).status_code == 409
    with app.state.sessions() as s:
        assert s.scalar(select(Interaction.status)) == "delivered"
        s.commit()


def test_a_refused_message_is_kept_for_another_try(login):
    client = login("counsellor1")
    client.post("/leads/1/optout")
    client.post("/leads/3/contact", data={"channel": "sms", "text": "x"})
    refused = contact(client, 7, "whatsapp", text="fees are ready")
    assert refused.status_code == 409 and "Nothing was sent" in refused.text


# ---- finding students and the pipeline ----

def test_find_stays_within_reach_and_logs_no_name(login, db):
    mine = db.leads()[0]
    others = {x.id for x in db.leads() if x.owner_id != mine.owner_id}
    client = login("counsellor1")
    page = client.post("/find", data={"name": mine.full_name.upper()}).text
    assert mine.id in listed_ids(page) and not others & set(listed_ids(page))
    detail = db.events("list.view")[-1].detail
    assert detail.startswith("page=find-") and mine.full_name.split()[0].lower() not in detail
    assert listed_ids(client.post("/find", data={"name": "%%"}).text) == []
    assert client.post("/find", data={"name": "a"}).status_code == 400


def test_finds_and_pipeline_count_towards_the_list_limit(app, settings):
    from dataclasses import replace
    client = office_client(create_app(replace(settings, list_pages_per_hour=2)),
                           follow_redirects=False)
    client.post("/login", data={"username": "manager", "password": PASSWORD})
    assert len(listed_ids(client.get("/pipeline").text)) == 25
    assert client.post("/find", data={"name": "an"}).status_code == 200
    assert client.post("/find", data={"name": "ar"}).status_code == 429
    assert client.get("/leads").status_code == 429
    assert client.get("/pipeline").status_code == 200  # already opened


def test_pipeline_counts_only_your_students(login, db):
    mine = [x for x in db.leads() if x.owner_id == db.user("counsellor1").id]
    page = login("counsellor1").get("/pipeline").text
    assert set(listed_ids(page)) <= {x.id for x in mine}
    for stage in workflow.OPEN:
        count = sum(x.stage == stage for x in mine)
        assert f"<span>{stage}</span><span>{count}</span>" in page


# ---- walk-ins ----

def test_walkin_registers_a_new_student(login, db):
    client = login("counsellor1")
    form = {"name": "Asha Test", "phone": "00000 99999", "age": "16", "text": "came with 98765 43210",
            "consent": "true"}
    new = client.post("/walkin", data=form)
    known = client.post("/walkin", data=form | {"phone": "00000 00002"})
    assert new.status_code == known.status_code == 303
    assert new.headers["location"] == known.headers["location"]  # does not say who is known
    assert db.leads()[-1].full_name == "Asha Test"
    page = login("manager").get("/leads/301").text
    assert "came with [phone removed]" in page and "under 18" in page
    assert "At the front desk" in page


@pytest.mark.parametrize("change", [{"phone": ""}, {"name": " "}, {"age": "7"}, {"age": "x"}])
def test_walkin_errors_save_nothing(login, db, change):
    form = {"name": "Asha", "phone": "00000 99999", "age": "", "text": ""} | change
    response = login("counsellor1").post("/walkin", data=form)
    assert response.status_code == 400 and "Nothing was saved" in response.text
    assert len(db.leads()) == 300


# ---- the blocked page, the watermark and the security page ----

def test_blocked_page_gives_a_reference_the_manager_can_find(app, login, db):
    response = office_client(app, gateway_headers(fingerprint="b" * 64)).get("/leads/1")
    event = db.events("gate.refused")[-1]
    assert "This device is not registered." in response.text
    assert f"<dt>Reference</dt><dd>{event.id}</dd>" in response.text
    assert response.headers["content-security-policy"] == gate_page.POLICY
    assert "/static/" not in response.text  # the gate refuses it every file
    page = login("manager").get("/devices").text
    assert f"Reference {event.id}" in page and "Device not registered" in page


def test_watermark_names_the_person_and_computer(login, app):
    response = login("counsellor1").get("/watermark.svg")
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "Asha Menon, test-laptop, " in response.text
    assert office_client(app, follow_redirects=False).get("/watermark.svg").status_code == 303


def test_held_rule_is_the_same_in_the_queue_and_on_the_page(full, later):
    app, _login = full
    for days in (0, 365, 366, 800):
        later(days=days)
        with app.state.sessions() as s:
            listed = set(s.scalars(select(LeadDetail.lead_id).where(workflow.held_sql())))
            ids = s.scalars(select(Lead.id)).all()
            assert listed == {i for i in ids if workflow.held_for_guardian(s, i)}
            s.commit()
