"""Stage 4: pipeline, call outcomes, allocation, homes, age and consent."""
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update

from app import channels, clock, workflow
from app.models import ConsentRecord, Interaction, Lead, LeadDetail, LeadMerge
from app.protect import Protector
from app.web import create_app

from .conftest import listed_ids

MINOR = 8  # seeded as 17, owned by counsellor2 in team 1


@pytest.fixture
def crm(app, settings):
    protector = Protector(settings.encryption_key, settings.hash_key)

    class Crm:
        def inbound(self, channel="webform", **fields):
            with app.state.sessions() as s:
                channels.receive(s, settings, protector, channel, **fields)
                s.commit()

        def detail(self, lead_id):
            with app.state.sessions() as s:
                return s.get(LeadDetail, lead_id)

        def lead(self, lead_id):
            with app.state.sessions() as s:
                return s.get(Lead, lead_id)

        def set(self, model, where, **values):
            with app.state.sessions() as s:
                s.execute(update(model).where(where).values(**values))
                s.commit()

        def rows(self, model):
            with app.state.sessions() as s:
                return s.scalars(select(model)).all()
    return Crm()


def stage_of(crm, lead_id, stage, next_on=None):
    crm.set(Lead, Lead.id == lead_id, stage=stage)
    crm.set(LeadDetail, LeadDetail.lead_id == lead_id, next_on=next_on)


def call(client, lead_id=1):
    return client.post(f"/leads/{lead_id}/contact", data={"channel": "call"})


# ---- pipeline and call outcomes ----

def test_every_open_lead_has_an_owner_and_a_next_action(crm):
    details = {d.lead_id: d for d in crm.rows(LeadDetail)}
    leads = crm.rows(Lead)
    assert {lead.stage for lead in leads} == set(workflow.STAGES)
    for lead in leads:
        assert lead.owner_id
        assert (details[lead.id].next_on is not None) == (lead.stage in workflow.OPEN)


@pytest.mark.parametrize("outcome,start,stage,days", [
    ("no_answer", "New", "New", 1), ("call_back", "New", "Contacted", 2),
    ("counselled", "Contacted", "Counselled", 3), ("counselled", "Paid", "Paid", 3),
    ("will_apply", "New", "Counselled", 1), ("not_interested", "Applied", "Dropped", None),
])
def test_one_click_outcome_sets_stage_and_next_action(login, crm, outcome, start, stage, days):
    stage_of(crm, 1, start, clock.today())
    client = login("counsellor1")
    assert "How did the call go?" not in client.get("/leads/1").text
    call(client)
    assert "How did the call go?" in client.get("/leads/1").text
    assert client.post("/leads/1/outcome", data={"outcome": outcome}).status_code == 303
    assert crm.lead(1).stage == stage
    assert crm.detail(1).next_on == (clock.today() + timedelta(days=days) if days else None)
    page = client.get("/leads/1").text
    assert workflow.OUTCOMES[outcome][0] in page and "How did the call go?" not in page


def test_outcome_needs_a_call(login, crm):
    client = login("counsellor1")
    assert client.post("/leads/1/outcome", data={"outcome": "counselled"}).status_code == 409
    call(client)
    assert client.post("/leads/1/outcome", data={"outcome": "made_up"}).status_code == 409


def test_stage_changes_are_checked_and_audited(login, crm, db):
    stage_of(crm, 1, "New", clock.today())
    client = login("counsellor1")
    assert client.post("/leads/1/stage", data={"stage": "Applied"}).status_code == 303
    assert crm.detail(1).next_on == clock.today() + timedelta(days=2)
    assert db.events("lead.stage")[-1].detail == "New to Applied"
    client.post("/leads/1/stage", data={"stage": "Enrolled"})
    assert crm.detail(1).next_on is None
    yesterday = str(clock.today() - timedelta(days=1))
    for data in ({"stage": "Won"}, {"stage": "Applied", "next_on": yesterday},
                 {"stage": "Applied", "next_on": "soon"}, {"stage": "Applied", "next_on": "9999-01-01"}):
        assert client.post("/leads/1/stage", data=data).status_code == 409
    assert crm.lead(1).stage == "Enrolled"


def test_a_message_from_the_student_makes_the_lead_due_today(crm):
    stage_of(crm, 1, "New", clock.today() + timedelta(days=5))
    stage_of(crm, 3, "Enrolled")
    crm.inbound("sms", phone="0000000001", text="hi")
    crm.inbound("sms", phone="0000000003", text="hi")
    assert crm.detail(1).next_on == clock.today() and crm.detail(3).next_on is None


# ---- allocation and reassignment ----

def test_new_leads_go_to_the_counsellor_with_fewest_open_leads(crm, db):
    crm.set(Lead, Lead.id > 0, stage="New")
    five = db.user("counsellor5").id
    owned = [lead.id for lead in crm.rows(Lead) if lead.owner_id == five][:2]
    crm.set(Lead, Lead.id.in_(owned), stage="Enrolled")  # 48 open; the others have 50
    for n in range(3):
        crm.inbound(phone=f"+91 00000 9999{n}", name=f"New {n}", text="x")
    new = crm.rows(Lead)[-3:]
    # two bring counsellor5 back to 50, then the lowest ID wins the tie
    assert [lead.owner_id for lead in new] == [five, five, db.user("counsellor1").id]
    assert [lead.team_id for lead in new] == [2, 2, 1]
    assert crm.detail(new[0].id).next_on == clock.today()


def test_merged_leads_do_not_count_as_work(app, crm, db):
    crm.set(Lead, Lead.id > 0, stage="New")
    six = db.user("counsellor6").id
    with app.state.sessions() as s:
        s.add(LeadMerge(lead_id=6, into_id=12, created_at=clock.now()))  # both counsellor6's
        s.commit()
        assert workflow.least_busy(s).id == six
        s.commit()


def test_team_lead_reassigns_within_the_team_only(login, crm, db):
    client = login("lead1")
    two, four = db.user("counsellor2").id, db.user("counsellor4").id
    assert client.post("/leads/1/reassign", data={"owner_id": four}).status_code == 409
    assert client.post("/leads/4/reassign", data={"owner_id": two}).status_code == 404
    assert client.post("/leads/1/reassign", data={"owner_id": two}).status_code == 303
    assert crm.lead(1).owner_id == two
    assert login("counsellor1").get("/leads/1").status_code == 404
    assert login("counsellor2").get("/leads/1").status_code == 200
    assert db.events("lead.reassigned")[-1].lead_id == 1


def test_counsellors_cannot_reassign(login, crm, db):
    client = login("counsellor1")
    owner = crm.lead(1).owner_id
    for target in (owner, db.user("counsellor2").id):
        assert client.post("/leads/1/reassign", data={"owner_id": target}).status_code == 409
    assert "Reassign" not in client.get("/leads/1").text


def test_manager_can_move_a_lead_to_another_team(login, crm, db):
    four = db.user("counsellor4")
    assert login("manager").post("/leads/1/reassign", data={"owner_id": four.id}).status_code == 303
    assert (crm.lead(1).owner_id, crm.lead(1).team_id) == (four.id, four.team_id)


@pytest.mark.parametrize("path,data", [
    ("outcome", {"outcome": "counselled"}), ("stage", {"stage": "Paid"}), ("age", {"age": 20}),
    ("consent", {"kind": "guardian", "how": "form"}), ("reassign", {"owner_id": 4}),
])
def test_no_action_on_a_lead_outside_your_reach(login, crm, db, path, data):
    before = crm.lead(2).stage
    assert login("counsellor1").post(f"/leads/2/{path}", data=data).status_code == 404
    assert crm.lead(2).stage == before and crm.rows(ConsentRecord) == []


# ---- homes ----

def test_counsellor_home_lists_own_due_leads(login, crm, db):
    me = db.user("counsellor1").id
    details = {d.lead_id: d.next_on for d in crm.rows(LeadDetail)}
    due = {x.id for x in crm.rows(Lead)
           if x.owner_id == me and details[x.id] and details[x.id] <= clock.today()}
    page = login("counsellor1").get("/home").text
    queue = page.split("students to contact</h2>")[1]
    assert due and set(listed_ids(queue)) == due
    assert f"{len(due)} students to contact" in page and "Review queue" not in page


def test_team_lead_home(login, crm):
    page = login("lead1").get("/home").text
    details = {d.lead_id: d.next_on for d in crm.rows(LeadDetail)}
    late = {x.id for x in crm.rows(Lead)
            if x.team_id == 1 and details[x.id] and details[x.id] < clock.today()}
    assert set(listed_ids(page)) <= late and len(listed_ids(page)) == min(25, len(late))
    assert f"{len(late)} late" in page
    assert "Asha Menon" in page and "Kavitha Subramanian" not in page and "Review queue: 0" in page


def test_manager_home_shows_totals_and_no_names(login, crm):
    crm.set(Lead, Lead.id > 0, stage="Dropped")
    crm.set(Lead, Lead.id <= 30, stage="Enrolled")
    page = login("manager").get("/home").text
    assert "10.0%" in page and "Chain intact" in page and "1 active, 0 revoked" in page
    assert listed_ids(page) == []


def test_home_counts_towards_the_list_limit(app, settings, login):
    from dataclasses import replace

    from .conftest import PASSWORD, office_client
    client = office_client(create_app(replace(settings, list_pages_per_hour=2)))
    client.post("/login", data={"username": "lead1", "password": PASSWORD},
                follow_redirects=False)
    assert [client.get(f"/leads?page={n}").status_code for n in (1, 2)] == [200, 200]
    page = client.get("/home")
    assert page.status_code == 200 and listed_ids(page.text) == []
    assert "limit of student lists" in page.text


# ---- age and consent ----

def test_outreach_to_a_minor_waits_for_guardian_consent(login, crm, db):
    client = login("counsellor2")
    assert "On hold" in client.get(f"/leads/{MINOR}").text
    for channel in ("call", "video", "sms", "email"):
        response = client.post(f"/leads/{MINOR}/contact", data={"channel": channel, "text": "hi"})
        assert response.status_code == 409 and "under 18" in response.text
    template = {"channel": "whatsapp", "template": "follow_up"}
    assert client.post(f"/leads/{MINOR}/contact", data=template).status_code == 409
    assert db.events("channel.refused")[-1].detail == "whatsapp guardian_consent"
    assert crm.rows(Interaction) == []

    contact_only = {"kind": "contact", "how": "call"}  # the student's own is not enough
    client.post(f"/leads/{MINOR}/consent", data=contact_only)
    assert call(client, MINOR).status_code == 409
    client.post(f"/leads/{MINOR}/consent", data={"kind": "guardian", "how": "code"})
    page = client.get(f"/leads/{MINOR}").text
    assert "Code sent to the guardian (simulated)" in page
    assert "nobody checks that this person is the guardian" in page
    assert call(client, MINOR).status_code == 303
    client.post(f"/leads/{MINOR}/consent", data={"kind": "guardian", "withdraw": "true"})
    assert call(client, MINOR).status_code == 409


def test_a_minor_can_still_write_to_us(crm):
    crm.inbound("sms", phone=f"00000{MINOR:05d}", text="hello")
    assert len(crm.rows(Interaction)) == 1


def test_counsellor_cannot_turn_a_minor_into_an_adult(login, crm):
    client = login("counsellor2")
    assert client.post(f"/leads/{MINOR}/age", data={"age": 18}).status_code == 409
    assert crm.detail(MINOR).age == 17
    assert login("lead1").post(f"/leads/{MINOR}/age", data={"age": 18}).status_code == 303
    assert call(client, MINOR).status_code == 303


def test_a_minor_grows_up(login, later):
    later(days=367)
    assert call(login("counsellor2"), MINOR).status_code == 303


def test_website_age_and_consent_are_recorded(login, crm):
    crm.inbound(phone="+91 00000 99999", name="Asha", age=16, consent=True, text="x")
    assert crm.detail(301).age == 16
    [record] = crm.rows(ConsentRecord)
    assert (record.lead_id, record.kind, record.given, record.how) == (301, "contact", True, "webform")
    assert call(login("manager"), 301).status_code == 409
    # A stranger typing the same number cannot make the student an adult.
    crm.inbound(phone="+91 00000 99999", name="Asha", age=30, consent=True, text="x")
    assert crm.detail(301).age == 16


def test_withdrawal_blocks_contact_and_staff_cannot_undo_it(login, crm):
    client = login("counsellor1")
    client.post("/leads/1/consent", data={"kind": "contact", "how": "call"})
    client.post("/leads/1/consent", data={"kind": "contact", "withdraw": "true"})
    assert call(client).status_code == 409
    assert client.post("/leads/1/consent", data={"kind": "contact", "how": "call"}).status_code == 409
    crm.inbound(phone="0000000001", consent=True, text="x")  # nor can the website
    assert call(client).status_code == 409
    crm.inbound("sms", phone="0000000001", text="START")
    assert call(client).status_code == 303
    assert [(r.given, r.how) for r in crm.rows(ConsentRecord)] == \
           [(True, "call"), (False, "staff"), (True, "sms")]


def test_consent_input_is_checked(login, crm):
    client = login("counsellor1")
    for data in ({"kind": "party", "how": "call"}, {"kind": "contact", "how": "vibes"},
                 {"kind": "contact"}):
        assert client.post("/leads/1/consent", data=data).status_code == 409
    assert crm.rows(ConsentRecord) == []


def test_merging_keeps_the_hold(app, settings, crm, login):
    protector = Protector(settings.encryption_key, settings.hash_key)
    with app.state.sessions() as s:
        user = s.get(Lead, 1).owner
        channels.merge(s, settings, protector, s.get(Lead, 1), s.get(Lead, MINOR), confirmed_by=user)
        s.commit()
    assert call(login("counsellor1")).status_code == 409


# ---- upgrade ----

def test_a_stage_3_database_is_upgraded(app, settings, crm):
    with app.state.sessions() as s:
        s.execute(text("DROP TABLE lead_details"))
        s.execute(text("DROP TABLE consent_records"))
        s.execute(text("UPDATE leads SET stage = 'Interested' WHERE id <= 10"))
        s.commit()
    create_app(settings)
    create_app(settings)  # a second start changes nothing
    assert crm.lead(1).stage == "Counselled"
    assert len(crm.rows(LeadDetail)) == 300
    for lead in crm.rows(Lead):
        assert (crm.detail(lead.id).next_on is not None) == (lead.stage in workflow.OPEN)
