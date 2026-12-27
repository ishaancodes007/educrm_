"""Stage 3: one gateway, one timeline, identity, the 24-hour rule and opt-out."""
import re

import pytest
from sqlalchemy import select

from app import channels
from app.models import Interaction, Lead, LeadMerge, ReviewItem
from app.protect import Protector


@pytest.fixture
def crm(app, settings):
    """Direct access to the gateway functions and rows."""
    protector = Protector(settings.encryption_key, settings.hash_key)

    class Crm:
        def inbound(self, channel, **sender):
            with app.state.sessions() as s:
                channels.receive(s, settings, protector, channel, **sender)
                s.commit()

        def rows(self, model=Interaction):
            with app.state.sessions() as s:
                return s.scalars(select(model)).all()

        def email(self, lead_id):
            with app.state.sessions() as s:
                return protector.decrypt(s.get(Lead, lead_id).email_enc)

        def change(self, lead_id, phone=None, email=None):
            with app.state.sessions() as s:
                lead = s.get(Lead, lead_id)
                if phone:
                    lead.phone_enc, lead.phone_hash = protector.encrypt(phone), protector.phone_hash(phone)
                if email:
                    lead.email_enc, lead.email_hash = protector.encrypt(email), protector.email_hash(email)
                s.commit()

        def merge(self, keep, drop):
            with app.state.sessions() as s:
                channels.merge(s, settings, protector, s.get(Lead, keep), s.get(Lead, drop))
                s.commit()
    return Crm()


def phone(lead_id):
    return f"+91 00000 {lead_id:05d}"


def simulate(client, channel, lead_id="", sender="", text=""):
    return client.post("/simulator", data={"channel": channel, "lead_id": lead_id,
                                           "sender": sender, "text": text})


def contact(client, lead_id, channel, **data):
    return client.post(f"/leads/{lead_id}/contact", data={"channel": channel, **data})


# ---- one timeline ----

def test_every_channel_lands_on_one_timeline(login, crm):
    client = login("counsellor1")
    for channel in ("whatsapp", "sms", "email", "call", "video"):
        assert simulate(client, channel, 1, text=f"in {channel}").status_code == 200
        assert contact(client, 1, channel, text=f"out {channel}").status_code == 303
    client.post("/leads/1/visit", data={"text": "came with parents"})
    crm.inbound("webchat", phone="0 00000-00001", text="from the website")

    page = client.get("/leads/1").text
    for channel in ("whatsapp", "sms", "email", "call", "video"):
        assert f"in {channel}" in page and f"out {channel}" in page
    assert "came with parents" in page and "from the website" in page
    assert page.count('class="sim">simulated') == 10
    assert len({row.lead_id for row in crm.rows()}) == 1 and len(crm.rows()) == 12


def test_the_number_is_looked_up_on_the_server(login, crm, monkeypatch, caplog):
    used = []
    monkeypatch.setattr(channels.Simulated, "deliver",
                        lambda self, address, text: used.append((address, text)) or "delivered")
    client = login("counsellor1")
    call, mail = contact(client, 1, "call"), contact(client, 1, "email", text="hello")
    assert used == [(phone(1), ""), (crm.email(1), "hello")]
    for response in (call, mail, client.get("/leads/1")):
        shown = response.text + str(response.headers)
        assert "0000000001" not in re.sub(r"\D", "", response.text) and crm.email(1) not in shown
    assert "00000 00001" not in caplog.text and crm.email(1) not in caplog.text


def test_contact_details_typed_into_messages_are_blanked(login, crm, db, monkeypatch):
    sent = []
    monkeypatch.setattr(channels.Simulated, "deliver",
                        lambda self, address, text: sent.append(text) or "delivered")
    client = login("counsellor1")
    simulate(client, "whatsapp", 1, text="my new number is 9 8 7 6 5-4 3 2 1 0")
    contact(client, 1, "sms", text="mail me at asha@example.com")
    client.post("/leads/1/visit", data={"text": "father: 98765.43210"})
    page = client.get("/leads/1").text
    assert page.count("[phone removed]") == 2 and page.count("[email removed]") == 1
    assert "asha" not in page and "43210" not in page
    assert sent == ["mail me at [email removed]"]  # nor does it reach the student
    assert not any("asha" in r.body or "43210" in r.body for r in crm.rows())
    assert not any("asha" in e.detail for e in db.events())


def test_messages_are_shown_as_text_not_html(login):
    client = login("counsellor1")
    simulate(client, "sms", 1, text="<script>alert(1)</script>")
    assert "<script>alert" not in client.get("/leads/1").text


# ---- permissions ----

@pytest.mark.parametrize("path,data", [
    ("/leads/2/contact", {"channel": "sms", "text": "x"}), ("/leads/2/contact", {"channel": "call"}),
    ("/leads/2/visit", {"text": "x"}), ("/leads/2/optout", {}),
    ("/simulator", {"channel": "sms", "lead_id": "2", "text": "x"}),
])
def test_nobody_acts_on_a_lead_they_cannot_see(login, crm, db, path, data):
    assert login("counsellor1").post(path, data=data).status_code == 404
    assert crm.rows() == []
    assert db.events("lead.refused")[-1].lead_id == 2


def test_sending_counts_towards_the_hourly_limit(login, crm):
    client = login("manager")
    for lead_id in range(1, 31):
        assert client.post(f"/leads/{lead_id}/visit", data={"text": "x"}).status_code == 303
    assert contact(client, 31, "call").status_code == 429
    assert len(crm.rows()) == 30


def test_simulator_does_not_reveal_who_a_number_belongs_to(login):
    client = login("counsellor1")
    known = simulate(client, "sms", sender=phone(2), text="x")
    unknown = simulate(client, "sms", sender="+91 00000 99999", text="x")
    assert known.status_code == 200 and known.text == unknown.text


def test_simulator_can_be_switched_off(app, settings):
    from dataclasses import replace

    from app.web import create_app
    from .conftest import PASSWORD, office_client
    client = office_client(create_app(replace(settings, simulator=False)))
    client.post("/login", data={"username": "manager", "password": PASSWORD})
    assert client.get("/simulator").status_code == 404
    assert "Simulator" not in client.get("/leads").text


# ---- WhatsApp's 24 hours ----

def test_free_text_only_within_24_hours(login, later, db):
    client = login("counsellor1")
    refused = contact(client, 1, "whatsapp", text="hello")
    assert refused.status_code == 409 and "Send a template instead" in refused.text
    assert db.events("channel.refused")[-1].detail == "whatsapp outside_24h"
    assert contact(client, 1, "whatsapp", template="follow_up").status_code == 303

    simulate(client, "whatsapp", 1, text="hi")
    assert contact(client, 1, "whatsapp", text="hello").status_code == 303
    later(hours=23, minutes=59)
    client = login("counsellor1")
    assert contact(client, 1, "whatsapp", text="still open").status_code == 303
    later(hours=24, minutes=1)
    client = login("counsellor1")
    assert contact(client, 1, "whatsapp", text="too late").status_code == 409
    assert contact(client, 1, "whatsapp", template="visit").status_code == 303


def test_other_channels_do_not_open_the_whatsapp_window(login, crm):
    client = login("counsellor1")
    simulate(client, "sms", 1, text="hi")
    crm.inbound("webchat", phone=phone(1), text="hi")
    assert contact(client, 1, "whatsapp", text="hello").status_code == 409


def test_only_listed_templates_and_channels(login, crm):
    client = login("counsellor1")
    assert contact(client, 1, "whatsapp", template="made_up").status_code == 409
    assert contact(client, 1, "sms", template="follow_up").status_code == 409
    for channel in ("webchat", "walkin", "pigeon"):
        assert contact(client, 1, channel, text="x").status_code == 409
    assert crm.rows() == []


# ---- opt-out ----

@pytest.mark.parametrize("channel", ["whatsapp", "sms", "email"])
def test_stop_blocks_every_channel_until_start(login, db, channel):
    client = login("counsellor1")
    simulate(client, channel, 1, text=" Stop. ")
    for out in ("whatsapp", "sms", "email", "call", "video"):
        assert contact(client, 1, out, text="hello").status_code == 409
    assert contact(client, 1, "whatsapp", template="follow_up").status_code == 409
    assert db.events("channel.refused")[-1].detail == "whatsapp opted_out"
    simulate(client, "sms", 1, text="START")
    assert contact(client, 1, "sms", text="hello").status_code == 303


def test_website_can_opt_out_but_not_back_in(login, crm):
    client = login("counsellor1")
    crm.inbound("webchat", phone=phone(1), text="stop")
    assert contact(client, 1, "call").status_code == 409
    crm.inbound("webchat", phone=phone(1), text="start")
    assert contact(client, 1, "call").status_code == 409


def test_counsellor_can_record_an_opt_out(login, db):
    client = login("counsellor1")
    assert client.post("/leads/1/optout").status_code == 303
    assert contact(client, 1, "call").status_code == 409
    assert db.events("optout.added")[-1].detail == "staff"


def test_a_sentence_containing_stop_is_not_an_opt_out(login):
    client = login("counsellor1")
    simulate(client, "sms", 1, text="which bus stop is nearest?")
    assert contact(client, 1, "sms", text="Main gate").status_code == 303


# ---- identity ----

def test_a_match_by_phone_or_email_goes_on_that_timeline(crm):
    crm.inbound("sms", phone="00000 00005", text="a")
    crm.inbound("email", email=crm.email(5).upper(), text="b")
    crm.inbound("webform", phone=phone(5), email=crm.email(5), text="c")
    assert [r.lead_id for r in crm.rows()] == [5, 5, 5]
    assert crm.rows(ReviewItem) == []


@pytest.mark.parametrize("case,reason", [
    ("shared phone", "several"), ("phone and email disagree", "conflict"),
    ("known phone, new email", "conflict"),
])
def test_doubtful_matches_go_to_the_review_queue(crm, case, reason):
    if case == "shared phone":
        crm.change(3, phone=phone(1))
        crm.inbound("sms", phone=phone(1), text="x")
    else:
        crm.inbound("webform", phone=phone(1), text="x",
                    email=crm.email(3) if "disagree" in case else "sibling@example.com")
    [item] = crm.rows(ReviewItem)
    assert item.reason == reason and crm.rows() == []


def test_stop_from_a_shared_phone_covers_every_lead_with_it(login, crm):
    crm.change(3, phone=phone(1))
    crm.inbound("sms", phone=phone(1), text="STOP")
    lead1 = login("lead1")
    assert contact(lead1, 1, "call").status_code == 409
    assert contact(lead1, 3, "call").status_code == 409


def test_exact_duplicates_merge_by_themselves(login, crm, db):
    crm.inbound("sms", phone=phone(3), text="earlier message")
    crm.change(3, phone=phone(1), email=crm.email(1))
    crm.inbound("sms", phone=phone(1), text="later message")
    assert {r.lead_id for r in crm.rows()} == {1}
    assert db.events("lead.merged")[-1].detail == "from=3 exact_match"
    assert login("lead1").get("/leads/3").status_code == 404


def test_merge_needs_both_details_or_a_team_lead(crm):
    crm.change(3, phone=phone(1))
    with pytest.raises(channels.Refused, match="needs_confirmation"):
        crm.merge(1, 3)
    assert crm.rows(LeadMerge) == []


def test_team_lead_confirms_a_merge(login, crm, db):
    old_email = crm.email(3)
    crm.change(3, phone=phone(1))
    crm.inbound("sms", phone=phone(1), text="who am I")
    client = login("lead1")
    assert "Matches several students" in client.get("/review").text
    response = client.post("/review/1", data={"action": "merge", "lead_id": 1, "other_id": 3})
    assert response.status_code == 303
    assert db.events("lead.merged")[-1].actor_id == db.user("lead1").id
    crm.inbound("email", email=old_email, text="old address still finds me")
    assert [r.lead_id for r in crm.rows()] == [1, 1]


def test_merge_only_between_the_listed_leads(login, crm):
    crm.change(3, phone=phone(1))
    crm.inbound("sms", phone=phone(1), text="x")
    client = login("lead1")
    for lead_id, other_id in ((1, 2), (1, 1), (1, 4)):
        client.post("/review/1", data={"action": "merge", "lead_id": lead_id, "other_id": other_id})
    assert crm.rows(LeadMerge) == []


def test_new_contact_becomes_one_allocated_lead(login, crm, db):
    for text in ("first", "second"):
        crm.inbound("webform", phone="+91 00000 99999", name="Asha 98765 43210", text=text)
    lead = db.leads()[-1]
    assert (lead.id, lead.full_name, lead.stage) == (301, "Asha [phone removed]", "New")
    assert [(r.lead_id, r.body) for r in crm.rows()] == [(301, "first"), (301, "second")]
    assert crm.rows(ReviewItem) == []
    page = login("manager").get("/leads/301").text
    assert "••••••••99" in page and "99999" not in page and "not given" in page  # no email


def test_stop_from_a_stranger_creates_no_lead(crm, db):
    crm.inbound("sms", phone="+91 00000 99999", text="STOP")
    assert len(db.leads()) == 300
    assert crm.rows(ReviewItem)[0].wants_stop


def test_sibling_on_a_shared_phone_becomes_their_own_lead(login, crm, db):
    crm.inbound("webform", phone=phone(1), email="sibling@example.com", name="Sibling",
                age=16, consent=True, text="x")
    client = login("lead1")
    assert "Phone and email disagree" in client.get("/review").text
    assert client.post("/review/1", data={"action": "new", "owner_id": 0}).status_code == 303
    lead = db.leads()[-1]
    assert (lead.id, lead.full_name, lead.team_id) == (301, "Sibling", 1)
    assert "under 18" in client.get("/leads/301").text  # what the form said is kept


def test_review_queue_permissions(login, crm, db):
    crm.change(6, phone=phone(4))  # leads 4 and 6 are in team 2
    crm.inbound("sms", phone=phone(4), text="team two only")
    assert login("counsellor4").get("/review").status_code == 403
    assert login("counsellor4").post("/review/1", data={"action": "dismiss"}).status_code == 403
    other = login("lead1")
    assert "team two only" not in other.get("/review").text
    assert other.post("/review/1", data={"action": "attach", "lead_id": 1}).status_code == 404
    mine = login("lead2")
    assert "team two only" in mine.get("/review").text
    assert mine.post("/review/1", data={"action": "attach", "lead_id": 1}).status_code == 409
    not_mine = db.user("counsellor1").id
    assert mine.post("/review/1", data={"action": "new", "owner_id": not_mine}).status_code == 409
    assert mine.post("/review/1", data={"action": "attach", "lead_id": 6}).status_code == 303
    assert mine.post("/review/1", data={"action": "attach", "lead_id": 6}).status_code == 404
    assert [r.lead_id for r in crm.rows()] == [6]


def test_audit_chain_holds_and_carries_no_message_text(login, crm, app, settings, db):
    from app import audit
    client = login("lead1")
    simulate(client, "whatsapp", 1, text="secret words")
    contact(client, 1, "whatsapp", text="secret answer")
    simulate(client, "sms", sender="+91 00000 99999", text="secret stranger")
    client.post("/review/1", data={"action": "dismiss"})
    assert not any("secret" in e.detail or "99999" in e.detail for e in db.events())
    with app.state.sessions() as s:
        assert audit.verify(s, settings.audit_key)[0]
