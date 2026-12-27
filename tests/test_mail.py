"""Real email against a mail server on this computer."""
import email
import email.policy
import time
from dataclasses import replace
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app import channels, mail, mail_setup, mail_text
from app.models import Interaction, Lead, ReviewItem
from app.protect import Protector
from app.web import create_app

from .fake_mail import FakeMail

STUDENT = "owner.test@mail.test-owner.in"  # stands for the owner's own address
US = "office@crm-office.in"


@pytest.fixture
def server():
    fake = FakeMail()
    yield fake
    fake.close()


@pytest.fixture
def settings(settings, server):
    return replace(settings, email_address=US, email_password=server.password,
                   smtp_host="127.0.0.1", smtp_port=server.smtp_port,
                   imap_host="127.0.0.1", imap_port=server.imap_port,
                   email_allowlist=(STUDENT,), office_name="City College")


@pytest.fixture
def post(app, settings, server):
    """The background worker's two jobs, run by hand."""
    protector = Protector(settings.encryption_key, settings.hash_key)
    args = (app.state.sessions, settings, protector)
    assert mail_setup.set_student(settings, 1, STUDENT) is None

    class Post:
        def send(self):
            return mail.send_waiting(*args)

        def read(self):
            connection = mail.connect_imap(settings)
            try:
                return mail.read_new(connection, *args)
            finally:
                connection.logout()

        def items(self, lead_id=1):
            with app.state.sessions() as db:
                return db.scalars(select(Interaction).where(Interaction.lead_id == lead_id)
                                  .order_by(Interaction.id)).all()

        def last_sent(self):
            to, raw = server.sent[-1]
            return to, email.message_from_bytes(raw, policy=email.policy.default)

        def arrive(self, text="", sender=STUDENT, answers=None, html=None, subject="Re: Your enquiry",
                   **headers):
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = sender, US, subject
            message["Message-ID"] = f"<in-{len(server.inbox)}@phone>"
            if answers:
                message["In-Reply-To"] = answers
            for name, value in headers.items():
                message[name.replace("_", "-")] = value
            message.set_content(text)
            if html:
                message.add_alternative(html, subtype="html")
            server.inbox.append(message.as_bytes())
            return message
    job = Post()
    job.read()  # the first look only notes where the inbox ends
    return job


def write(client, text="Fees are ₹2,15,000 a year.", lead_id=1):
    return client.post(f"/leads/{lead_id}/contact", data={"channel": "email", "text": text})


# ---- sending ----

def test_goes_out_in_the_background(login, post, db):
    client = login("counsellor1")
    assert write(client).headers["location"].endswith("done=queued")
    assert "Sending" in client.get("/leads/1").text
    assert post.send() == 1
    to, message = post.last_sent()
    assert to == [STUDENT] and message["From"] == f"City College <{US}>"
    body = message.get_content()
    assert "₹2,15,000" in body and "Asha Menon, City College" in body and "Write STOP" in body
    page = client.get("/leads/1").text
    assert "Sent</span>" in page and STUDENT not in page and "This sends a real email" in page
    item = post.items()[-1]
    assert item.status == "sent" and not item.simulated
    assert db.events("mail.sent")[-1].detail == f"interaction={item.id}"
    assert post.send() == 0  # once only


def test_private_numbers_are_removed_before_it_goes(login, post):
    write(login("counsellor1"), "Call me on 98765 43210")
    post.send()
    assert "98765" not in post.last_sent()[1].get_content()


@pytest.mark.parametrize("allowed,text", [((STUDENT,), "made-up student"), ((), "made-up student")])
def test_never_to_seeded_or_unlisted_addresses(login, post, server, allowed, text):
    response = write(login("counsellor2"), lead_id=2)
    assert response.status_code == 409 and text in response.text
    assert post.send() == 0 and server.sent == []


def test_only_to_the_list(settings):
    for allowed, fine in ((("other@x.in",), False), ((), False), ((STUDENT,), True), (("*",), True)):
        adapter = mail.RealEmail(replace(settings, email_allowlist=allowed))
        assert (adapter.refuses(STUDENT.upper()) is None) == fine
        assert adapter.refuses("a.b1@mail.example") and adapter.refuses("a@example.com")
        assert STUDENT not in (adapter.refuses(STUDENT) or "")


@pytest.mark.parametrize("problem,text", [
    ("login", "refused our password"), ("address", "address was refused"),
    ("server", "could not be reached")])
def test_a_failure_keeps_the_message_and_offers_a_retry(login, post, server, app, settings, problem,
                                                        text, monkeypatch):
    client = login("counsellor1")
    write(client)
    if problem == "login":
        server.password = "changed"
    elif problem == "address":
        server.refuse_address = True
    else:
        monkeypatch.setattr(mail, "connect_smtp", lambda s: (_ for _ in ()).throw(OSError(STUDENT)))
    post.send()
    page = client.get("/leads/1").text
    assert "Not sent" in page and text in page and "Send again" in page and "2,15,000" in page
    assert post.send() == 0  # it does not try again by itself
    server.password, server.refuse_address = settings.email_password, False
    monkeypatch.undo()
    item = post.items()[-1]
    assert client.post(f"/leads/1/retry/{item.id}").status_code == 303
    assert post.send() == 1 and post.items()[-1].status == "sent"
    assert client.post(f"/leads/1/retry/{item.id}").status_code == 409  # already gone


def test_retry_is_only_for_the_students_own_counsellor(login, post, server):
    server.refuse_address = True
    write(login("counsellor1"))
    post.send()
    item = post.items()[-1].id
    assert login("counsellor2").post(f"/leads/1/retry/{item}").status_code == 404
    assert login("counsellor2").post(f"/leads/2/retry/{item}").status_code == 409


def test_stop_beats_a_waiting_email(login, post, server, app, settings):
    client = login("counsellor1")
    write(client)
    client.post("/leads/1/optout")
    post.send()
    assert server.sent == [] and "stopped before it went" in client.get("/leads/1").text


def test_a_crash_while_sending_is_not_hidden(login, post, app, settings):
    write(login("counsellor1"))
    with app.state.sessions() as db:
        db.scalar(select(mail.MailItem)).state = "sending"
        db.commit()
    mail.recover(app.state.sessions, settings)
    assert "may have gone" in login("counsellor1").get("/leads/1").text


# ---- receiving ----

def exchange(login, post):
    write(login("counsellor1"))
    post.send()
    return str(post.last_sent()[1]["Message-ID"])


QUOTED = ("Yes, my number is 98765 43210. What about the hostel?\n\n"
          "On Sun, 27 Dec 2026 at 4:10 pm, City College\n<office@crm-office.in> wrote:\n\n"
          "> Fees are 2,15,000 a year.\n> --\n> Reply to this email to answer us. "
          "Write STOP to hear no more from us.\n")


def test_a_reply_lands_on_the_timeline(login, post, db):
    ours = exchange(login, post)
    post.arrive(QUOTED, answers=ours)
    assert post.read() == 1 and post.read() == 0
    item = post.items()[-1]
    assert item.body == "Yes, my number is [phone removed]. What about the hostel?"
    assert item.direction == "in" and not item.simulated
    page = login("counsellor1").get("/leads/1").text
    assert "sender not verified" not in page and "98765" not in page
    assert "opted out" not in page and "asking us to stop" not in page  # our own footer is not a STOP
    write(login("counsellor1"), "Hostel is separate.")
    post.send()
    assert post.last_sent()[1]["In-Reply-To"] == "<in-0@phone>"


def test_an_open_page_shows_that_it_went_and_the_reply(login, post):
    import re
    client = login("counsellor1")
    write(client)
    poll = re.search(r'hx-get="(/leads/1/updates[^"]+)"', client.get("/leads/1").text)[1]
    poll = poll.replace("&amp;", "&")
    assert client.get(poll).status_code == 204
    post.send()
    fresh = client.get(poll)
    assert fresh.status_code == 200 and "Sent</span>" in fresh.text


def test_someone_else_quoting_our_message_is_not_believed(login, post, app):
    ours = exchange(login, post)
    post.arrive("Send me the marks", sender="Thief <thief@else.in>", answers=ours)
    post.read()
    assert post.items()[-1].direction == "out"  # not on this student's timeline
    with app.state.sessions() as db:
        new = db.scalar(select(Lead).order_by(Lead.id.desc()).limit(1))
        assert new.full_name == "Thief"
    assert "sender not verified" in login("manager").get(f"/leads/{new.id}").text


def test_same_address_without_our_id_is_marked(login, post):
    post.arrive("Hello again", subject="A question")
    post.read()
    page = login("counsellor1").get("/leads/1").text
    assert "A question" in page and "sender not verified" in page


def test_stop_by_email(login, post):
    ours = exchange(login, post)
    post.arrive("STOP\n\n> Fees are", answers=ours)
    post.read()
    assert write(login("counsellor1")).status_code == 409
    post.arrive("START", subject="Re: hi")  # a forged From could undo the stop
    post.read()
    assert write(login("counsellor1")).status_code == 409
    post.arrive("START", answers=ours)
    post.read()
    assert write(login("counsellor1")).status_code == 303


def test_a_bounce_shows_as_a_failed_delivery(login, post, server):
    ours = exchange(login, post)
    report = (f"From: Mail Delivery Subsystem <mailer-daemon@mail.in>\r\nMessage-ID: <b@x>\r\n"
              "Subject: Failed\r\nMIME-Version: 1.0\r\n"
              'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\r\n\r\n'
              "--b\r\nContent-Type: text/plain\r\n\r\nNo such user\r\n--b\r\n"
              "Content-Type: message/delivery-status\r\n\r\nReporting-MTA: dns; x\r\n\r\n"
              "Final-Recipient: rfc822; x\r\nAction: %s\r\n\r\n--b\r\nContent-Type: message/rfc822"
              f"\r\n\r\nMessage-ID: {ours}\r\nSubject: x\r\n\r\nhi\r\n--b--\r\n")
    server.inbox.append((report % "delayed").encode())
    post.read()
    assert post.items()[-1].status == "sent"
    server.inbox.append((report % "failed").replace("<b@x>", "<c@x>").encode())
    post.read()
    assert post.items()[-1].status == "not sent"
    assert "It came back" in login("counsellor1").get("/leads/1").text


def test_machines_change_nothing(login, post, app, db):
    ours = exchange(login, post)
    leads = len(db.leads())
    post.arrive("I am away. STOP", answers=ours, Auto_Submitted="auto-replied")
    post.arrive("Sale!", sender="shop@shop.in", List_Unsubscribe="<x>", subject="Sale")
    post.arrive("New sign-in", sender="Google <no-reply@accounts.google.com>", subject="Alert")
    post.arrive("Away", sender="other@else.in", Auto_Submitted="auto-replied")
    assert post.read() == 4
    assert len(db.leads()) == leads
    page = login("counsellor1").get("/leads/1").text
    assert "Automatic reply" in page and "opted out" not in page
    assert [e.detail for e in db.events("mail.ignored")] == ["bulk", "bulk", "automatic"]


def test_old_mail_and_copies_of_ours_are_left_alone(login, post, server, app, settings):
    exchange(login, post)
    server.inbox.append(server.sent[-1][1])  # sent to ourselves
    post.arrive("same twice")
    server.inbox.append(server.inbox[-1])
    before = len(post.items())
    post.read()
    assert len(post.items()) == before + 1
    server.validity += 1  # the mailbox was rebuilt: do not take everything in again
    assert post.read() == 0


def test_an_odd_email_does_not_block_the_rest(login, post, server, db):
    server.inbox += [b"\xff\xfe\x00 not an email", b"From: \r\n\r\n", b"From: a@b.in, c@d.in\r\n\r\nx"]
    post.arrive("After the odd ones")
    post.read()
    assert post.items()[-1].body.endswith("After the odd ones")


def test_nothing_from_a_mail_reaches_the_log(login, post, caplog, db):
    ours = exchange(login, post)
    post.arrive(QUOTED, answers=ours)
    post.read()
    everything = caplog.text + " ".join(e.detail for e in db.events())
    assert STUDENT not in everything and "98765" not in everything


# ---- reading ----

@pytest.mark.parametrize("text,expected", [
    ("Thanks\n\nSent from my iPhone", "Thanks"),
    ("Ok\n-- \nRohit\n98765 43210", "Ok"),
    ("Ok\n\n-----Original Message-----\nFrom: x", "Ok"),
    ("Ok\n________________________________\nFrom: City <a@b.in>\nSent: Sunday", "Ok"),
    ("ठीक है\n\n27 दिस॰ 2026 को City College <a@b.in> ने लिखा:\n> hi", "ठीक है"),
    ("On Monday I wrote: a letter\nand sent it", "On Monday I wrote: a letter\nand sent it"),
    ("My marks:\n> 80\nmaths 78", "My marks:\nmaths 78"),
    ("Hi\n\n\n\n\nthere", "Hi\n\nthere"),
])
def test_only_the_new_words_are_kept(text, expected):
    assert mail_text.newest(text) == expected


def test_html_only_mail_and_attachments():
    message = EmailMessage()
    message["Subject"] = "Re: x"
    message.set_content("<style>p{}</style><p>Is the <b>fee</b> 2 lakh?<br>Tell me</p>"
                        "<div class='gmail_quote'>On x wrote:<blockquote>STOP</blockquote></div>"
                        "<script>alert(1)</script>", subtype="html")
    message.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="98765 43210.pdf")
    assert mail_text.read(message) == f"Is the fee 2 lakh?\nTell me\n{mail_text.ATTACHED}"


# ---- setting up ----

def test_setup_command_writes_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\nEMAIL_ADDRESS=\n# note\n", encoding="utf-8")
    mail_setup.save({"EMAIL_ADDRESS": "x@y.in", "EMAIL_ALLOWLIST": "z@y.in"}, env)
    assert env.read_text(encoding="utf-8") == "A=1\nEMAIL_ADDRESS=x@y.in\n# note\nEMAIL_ALLOWLIST=z@y.in\n"


def test_student_address_command(post, settings, db):
    assert "Another student" in mail_setup.set_student(settings, 2, STUDENT)
    assert "no student" in mail_setup.set_student(settings, 9999, "a@b.in")
    assert "not an email" in mail_setup.set_student(settings, 2, "a b")
    assert STUDENT not in " ".join(e.detail for e in db.events("lead.email_changed"))


def test_without_settings_email_stays_simulated(settings):
    off = replace(settings, email_password="")
    assert channels.adapter_for(off, "email").simulated
    assert create_app(off)


def test_the_worker_runs_by_itself(app, settings, server, login, post):
    worker = mail.Worker(app.state.sessions, settings,
                         Protector(settings.encryption_key, settings.hash_key), every=0.1)
    worker.start()
    try:
        write(login("counsellor1"))
        for _ in range(50):
            if server.sent:
                break
            time.sleep(0.05)
        post.arrive("I am here", answers=str(post.last_sent()[1]["Message-ID"]))
        for _ in range(60):
            if post.items()[-1].body == "I am here":
                break
            time.sleep(0.05)
        assert post.items()[-1].body == "I am here" and worker.checked_at and not worker.problem
    finally:
        worker.stop()
