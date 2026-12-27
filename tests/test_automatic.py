"""Automatic messages and staff notifications."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import automatic, channels, clock, notify, workflow
from app.models import (AgreedPlan, AutoSent, Interaction, Lead, LeadDetail, StaffNotice, StageSince,
                        StopFlag, User)
from app.protect import Protector

from .conftest import office_client

NOON = datetime(2026, 12, 23, 6, 30)  # Wednesday, 12:00 in India


@pytest.fixture
def at(monkeypatch):
    """at(hours=3): the clock stands that long after noon."""
    def _at(**delta):
        monkeypatch.setattr(clock, "now", lambda: NOON + timedelta(**delta))
    _at()
    return _at


@pytest.fixture
def office(app, settings, at):
    protector = Protector(settings.encryption_key, settings.hash_key)

    class Office:
        def do(self, work):
            with app.state.sessions() as s:
                result = work(s)
                s.commit()
                return result

        def on(self, *names):
            self.do(lambda s: [automatic.switch(s, settings, n, True) for n in ("all", *names)])

        def run(self):
            return automatic.run(app.state.sessions, settings, protector)

        def enquire(self, consent=True, phone="+91 00000 77001", text="Hello", channel="webform", **more):
            self.do(lambda s: channels.receive(s, settings, protector, channel, phone=phone,
                                               text=text, name="Tara Rane", course="MBA",
                                               consent=consent, **more))
            return self.do(lambda s: s.scalar(select(func.max(Lead.id))))

        def agree(self, lead_id):
            self.do(lambda s: workflow.record_consent(s, settings, lead_id, "contact", True, "call"))

        def add(self, lead_id, channel, direction, status="delivered", body="", kind="text"):
            self.do(lambda s: s.add(Interaction(
                lead_id=lead_id, channel=channel, direction=direction, kind=kind, body=body,
                status=status, simulated=True, from_hash="", created_at=clock.now())))

        def missed(self, lead_id):
            self.add(lead_id, "call", "out", "No answer", kind="call")

        def auto(self, lead_id):
            return self.do(lambda s: s.scalars(select(Interaction).where(
                Interaction.lead_id == lead_id, Interaction.kind == "automatic")
                .order_by(Interaction.id)).all())

        def notices(self, username):
            return self.do(lambda s: [(n.kind, n.lead_id) for n in s.scalars(
                select(StaffNotice).join(User, User.id == StaffNotice.user_id)
                .where(User.username == username).order_by(StaffNotice.id))])

        def set(self, model, lead_id, **values):
            def work(s):
                row = s.get(model, lead_id) or model(lead_id=lead_id)
                for name, value in values.items():
                    setattr(row, name, value)
                s.add(row)
            self.do(work)
    return Office()


# ---- the rules ----

def test_off_by_default(office):
    office.enquire()
    assert office.run() == 0


def test_thanks_for_an_enquiry_once_with_the_counsellors_name(office, login):
    office.on("enquiry")
    lead_id = office.enquire()
    assert office.run() == 1 and office.run() == 0
    [item] = office.auto(lead_id)
    owner = office.do(lambda s: s.get(Lead, lead_id).owner.full_name)
    assert owner in item.body and "about MBA" in item.body and item.body.endswith(automatic.STOP_LINE)
    assert item.channel == "sms" and item.simulated and item.actor_id is None
    page = login("manager").get(f"/leads/{lead_id}").text
    assert "sent automatically" in page and "Reply STOP" in page


def test_a_made_up_course_is_not_repeated(office, settings, app):
    office.on("enquiry")
    protector = Protector(settings.encryption_key, settings.hash_key)
    office.do(lambda s: channels.receive(s, settings, protector, "webform", phone="+91 00000 77001",
                                         text="x", course="cheap loans at evil.test", consent=True))
    office.run()
    lead_id = office.do(lambda s: s.scalar(select(func.max(Lead.id))))
    assert "loans" not in office.auto(lead_id)[0].body


def test_switching_on_does_not_write_to_old_students(office, at):
    lead_id = office.enquire()
    office.missed(1)
    office.agree(1)
    at(minutes=2)
    office.on("enquiry", "missed_call", "tomorrow", "unpaid")
    assert office.run() == 0 and office.auto(lead_id) == []


def test_missed_call(office):
    office.on("missed_call")
    office.agree(1)
    office.missed(1)
    assert office.run() == 1 and "could not reach you" in office.auto(1)[0].body
    office.missed(1)  # a second call the same day: at most one message a day
    assert office.run() == 0


def test_no_message_if_a_later_call_was_answered(office):
    office.on("missed_call")
    office.agree(1)
    office.missed(1)
    office.add(1, "call", "out", "Counselled", kind="call")
    assert office.run() == 0


def test_reminder_only_for_a_day_that_was_agreed(office, at, login):
    office.on("tomorrow")
    office.agree(1)
    office.agree(7)
    tomorrow = clock.today() + timedelta(days=1)
    for lead_id in (1, 7):
        office.do(lambda s, i=lead_id: setattr(s.get(Lead, i), "stage", "Contacted"))
        office.set(LeadDetail, lead_id, next_on=tomorrow, age=19)
    office.set(AgreedPlan, 1, on=tomorrow, at=clock.now())
    assert office.run() == 1
    assert "Thursday" in office.auto(1)[0].body and office.auto(7) == []


def test_choosing_a_date_records_the_agreement(office, app, login):
    client = login("counsellor1")
    day = clock.today() + timedelta(days=5)
    client.post("/leads/1/stage", data={"stage": "Contacted", "next_on": str(day)})
    assert office.do(lambda s: s.get(AgreedPlan, 1).on) == day
    client.post("/leads/7/stage", data={"stage": "Contacted", "next_on": ""})
    assert office.do(lambda s: s.get(AgreedPlan, 7)) is None


def test_unpaid_after_three_days_unless_a_question_is_open(office, at):
    office.on("unpaid")
    for lead_id in (1, 7):
        office.agree(lead_id)
        office.do(lambda s, i=lead_id: setattr(s.get(Lead, i), "stage", "Applied"))
        office.set(StageSince, lead_id, at=clock.now())
        office.set(LeadDetail, lead_id, age=19)
    office.add(7, "whatsapp", "in", "received", "How do I pay?")
    at(days=2, hours=23)
    assert office.run() == 0
    at(days=3, minutes=1)
    assert office.run() == 1 and len(office.auto(1)) == 1
    assert office.auto(7) == [] and ("held_back", 7) in office.notices("counsellor1")


# ---- checks before every message ----

def test_needs_consent_no_opt_out_no_flag_and_no_guardian_hold(office, settings):
    office.on("enquiry", "missed_call")
    office.enquire(consent=False)
    office.enquire(phone="+91 00000 77002", age=16)
    stopped, flagged = 1, 7
    for lead_id in (stopped, flagged):
        office.agree(lead_id)
        office.missed(lead_id)
    office.do(lambda s: channels.opt_out(s, settings, stopped, "whatsapp"))
    office.do(lambda s: s.add(StopFlag(lead_id=flagged, created_at=clock.now())))
    office.missed(13)  # nobody ever recorded consent
    assert office.run() == 0


def test_quiet_hours_but_a_new_enquiry_is_thanked_at_once(office, at):
    office.on("enquiry", "missed_call")
    at(hours=8)  # 8 pm
    office.agree(1)
    office.missed(1)
    lead_id = office.enquire()
    assert office.run() == 1 and office.auto(1) == [] and len(office.auto(lead_id)) == 1
    late = office.enquire(phone="+91 00000 77003")
    at(hours=9)  # it was not sent within 15 minutes, so it waits for the morning
    assert office.run() == 0
    at(hours=21.9)
    assert office.run() == 0
    at(hours=22.1)
    assert office.run() == 1 and len(office.auto(late)) == 1


def test_at_most_three_a_week(office, at):
    office.on("missed_call")
    office.agree(1)
    sent = []
    for day in range(9):
        at(days=day)
        office.missed(1)
        sent.append(office.run())
    assert sent == [1, 1, 1, 0, 0, 0, 0, 1, 1]


def test_a_student_who_wrote_meanwhile_is_handed_to_the_counsellor(office, at):
    office.on("missed_call")
    office.agree(1)
    office.missed(1)
    at(minutes=1)
    office.add(1, "whatsapp", "in", "received", "I was in class")
    assert office.run() == 0 and office.auto(1) == []
    assert ("held_back", 1) in office.notices("counsellor1")
    at(minutes=2)
    office.run()
    assert office.notices("counsellor1").count(("held_back", 1)) == 1


def test_whatsapp_only_inside_its_window(office, at, settings):
    office.on("missed_call")
    protector = Protector(settings.encryption_key, settings.hash_key)
    office.agree(1)
    office.do(lambda s: channels.receive(s, settings, protector, "whatsapp",
                                         phone="+91 00000 00001", text="Hi"))
    at(minutes=1)
    office.missed(1)
    office.run()
    assert office.auto(1)[-1].channel == "whatsapp"
    at(days=2)
    office.missed(1)
    office.run()
    assert office.auto(1)[-1].channel == "sms"


def test_once_only_even_after_a_restart_or_a_race(office, app, settings, at):
    office.on("enquiry")
    office.enquire()
    due = office.do(automatic.due)
    assert office.run() == 1
    # A second process that had already decided to send it.
    at(days=1)
    protector = Protector(settings.encryption_key, settings.hash_key)
    from sqlalchemy.exc import IntegrityError
    with app.state.sessions() as s, pytest.raises(IntegrityError):
        automatic._one(s, settings, protector, *due[0])
    assert office.do(lambda s: s.scalar(select(func.count()).select_from(AutoSent))) == 1


def test_automatic_messages_do_not_count_as_our_answer(office, login):
    office.on("enquiry")
    office.enquire()
    office.run()
    page = login("lead1").get("/home").text
    assert "none yet" in page  # first response is still open


# ---- the manager's page ----

def test_manager_switches_rules_and_sees_the_wording(login, db):
    client = login("manager")
    page = client.get("/automatic").text
    assert "Automatic messages are off" in page and "Thank you for your enquiry" in page
    client.post("/automatic", data={"name": "all", "on": "1"})
    client.post("/automatic", data={"name": "enquiry", "on": "1"})
    assert "Automatic messages are on" in client.get("/automatic").text
    assert "On, 1 of 4" in client.get("/home").text
    client.post("/automatic", data={"name": "all"})
    assert "Automatic messages are off" in client.get("/automatic").text
    assert [e.detail for e in db.events("automatic.on")] == ["all", "enquiry"]
    client.post("/automatic", data={"name": "<x>", "on": "1"})
    assert len(db.events("automatic.on")) == 2


@pytest.mark.parametrize("username", ["counsellor1", "lead1"])
def test_only_the_manager(login, db, username):
    client = login(username)
    assert client.get("/automatic").status_code == 403
    assert client.post("/automatic", data={"name": "all", "on": "1"}).status_code == 403
    assert db.events("automatic.on") == [] and len(db.events("automatic.refused")) == 2


# ---- notifications ----

def bell(client):
    import re
    return int(re.search(r'data-unread="(\d+)"', client.get("/password").text)[1])


def test_a_reply_an_assignment_and_reading_them(office, login, settings):
    client = login("counsellor1")
    assert bell(client) == 0
    protector = Protector(settings.encryption_key, settings.hash_key)
    for text in ("Percentage is 80", "Are you there?"):
        office.do(lambda s, t=text: channels.receive(s, settings, protector, "whatsapp",
                                                     phone="+91 00000 00001", text=t))
    login("lead1").post("/leads/2/reassign", data={"owner_id": office.do(
        lambda s: s.scalar(select(User.id).where(User.username == "counsellor1")))})
    assert bell(client) == 2  # two messages from one student are one notification
    assert client.get("/notifications/count?seen=2").status_code == 204
    fresh = client.get("/notifications/count?seen=0")
    assert 'data-unread="2"' in fresh.text and "/leads/" not in fresh.text
    page = client.get("/notifications").text
    assert "</a> wrote to us" in page and "was given to you" in page and "Percentage" not in page
    assert bell(client) == 0


def test_opening_the_student_reads_their_notification(office, login):
    office.do(lambda s: notify.tell(s, s.get(Lead, 1).owner_id, "replied", 1))
    client = login("counsellor1")
    assert bell(client) == 1
    client.get("/leads/1")
    assert bell(client) == 0


def test_no_names_of_students_who_moved_away(office, login):
    office.do(lambda s: notify.tell(s, s.scalar(select(User.id).where(
        User.username == "counsellor2")), "replied", 1))
    client = login("counsellor2")
    assert bell(client) == 0 and "/leads/1\"" not in client.get("/notifications").text


def test_notifications_count_as_a_list(office, login, db):
    office.do(lambda s: notify.tell(s, s.get(Lead, 1).owner_id, "late", 1))
    login("counsellor1").get("/notifications")
    detail = db.events("list.view")[-1].detail
    assert detail.startswith("page=notifications ") and detail.endswith("ids=1")


def test_a_day_late_once(office, at):
    office.do(lambda s: setattr(s.get(Lead, 1), "stage", "Contacted"))
    office.set(LeadDetail, 1, next_on=clock.today() - timedelta(days=1))
    for _ in range(2):
        office.do(notify.check)
    assert office.notices("counsellor1").count(("late", 1)) == 1


def test_manager_hears_about_refused_computers_and_unusual_viewing(office, login, app):
    from .conftest import gateway_headers
    stranger = office_client(app, gateway_headers(fingerprint="b" * 64))
    assert stranger.get("/").status_code == 403
    client = login("counsellor1")
    for lead_id in range(1, 80, 6):
        client.get(f"/leads/{lead_id}")
    office.do(notify.check)
    office.do(notify.check)
    assert sorted(k for k, _ in office.notices("manager")) == ["refused", "unusual"]
    page = login("manager").get("/notifications").text
    assert "it is not registered" in page and "Asha Menon is viewing" in page


def test_the_background_check_collects_the_website(office, app, settings):
    worker = automatic.Worker(app.state.sessions, settings,
                              Protector(settings.encryption_key, settings.hash_key), every=0.05)
    worker.start()
    worker.stop()
    assert not worker.thread.is_alive()


def test_leaving_staff_gives_one_line_not_fifty(office, login):
    client = login("manager")
    person = office.do(lambda s: s.scalar(select(User.id).where(User.username == "counsellor1")))
    client.post(f"/staff/{person}", data={"action": "off"})
    assert office.notices("counsellor2") == [("moved", None)]
    assert "Students moved to you" in login("counsellor2").get("/notifications").text
