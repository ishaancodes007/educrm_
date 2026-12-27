"""Real email: an outbox that a background worker sends, and an inbox it reads.

A page only puts a message in the outbox, so a slow or broken mail server never
holds it up and never loses the message. Addresses are looked up on the server at
the moment of sending, and never logged.
"""
import email
import email.policy
import imaplib
import logging
import re
import smtplib
import threading
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, channels, clock, mail_text
from .models import Interaction, Lead, MailItem, SystemState
from .protect import normalize_email

log = logging.getLogger("educrm.mail")
TIMEOUT = 20
READ_AT_MOST = 1_000_000  # bytes of one email; attachments are not opened anyway
FOOTER = "Reply to this email to answer us. Write STOP to hear no more from us."
REASONS = {
    "server": "The mail server could not be reached.",
    "login": "The mail account refused our password.",
    "address": "The student's address was refused.",
    "bounced": "It came back: the address does not accept it.",
    "stopped": "EduCRM stopped while sending it, so it may have gone.",
    "blocked": "Contact with this student was stopped before it went.",
}
wake = threading.Event()  # set when something is put in the outbox


class RealEmail(channels.Adapter):
    queued = True

    def __init__(self, settings):
        super().__init__("Email", address="email")
        self.settings = settings

    def refuses(self, address: str) -> str | None:
        address, allowed = normalize_email(address), self.settings.email_allowlist
        if re.search(r"[@.](example|test|invalid|localhost)$|[@.]example\.(com|net|org)$", address):
            return "This is a made-up student with a made-up address, so a real email cannot go."
        if "*" not in allowed and address not in allowed:
            return ("Real email goes only to the test addresses on the server's list. "
                    "This student's address is not on it.")
        return None

    def deliver(self, address: str, text: str, message_id="", answers="", by="",
                automatic=False) -> str:
        s, message = self.settings, EmailMessage()
        message["From"] = formataddr((s.office_name, s.email_address))
        message["To"] = address
        message["Subject"] = f"{'Re: ' if answers else ''}Your enquiry to {s.office_name}"
        message["Message-ID"] = message_id
        if answers:
            message["In-Reply-To"] = message["References"] = answers
        if automatic:
            message["Auto-Submitted"] = "auto-generated"
        sign = f"{by}, {s.office_name}" if by else s.office_name
        message.set_content(f"{text}\n\n-- \n{sign}\n{FOOTER}\n")
        with connect_smtp(s) as server:
            server.send_message(message)
        return "sent"


def _here(host: str) -> bool:
    return host in ("127.0.0.1", "localhost")


def connect_smtp(settings) -> smtplib.SMTP:
    """Always encrypted, except to a test server on this computer."""
    host, port = settings.smtp_host, settings.smtp_port
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT)
    else:
        server = smtplib.SMTP(host, port, timeout=TIMEOUT)
        if not _here(host):
            server.starttls()
    server.login(settings.email_address, settings.email_password)
    return server


def connect_imap(settings) -> imaplib.IMAP4:
    kind = imaplib.IMAP4 if _here(settings.imap_host) else imaplib.IMAP4_SSL
    server = kind(settings.imap_host, settings.imap_port, timeout=TIMEOUT)
    server.login(settings.email_address, settings.email_password)
    return server


# ---- outbox ----

def queue(db: Session, settings, item: Interaction) -> None:
    domain = settings.email_address.partition("@")[2] or "localhost"
    db.add(MailItem(interaction_id=item.id, message_id=make_msgid(domain=domain), outgoing=True,
                    state="queued", reason="", verified=False))
    db.flush()
    wake.set()


def retry(db: Session, settings, protector, user, lead: Lead, interaction_id: int) -> None:
    row = mail_of(db, interaction_id)
    item = db.get(Interaction, interaction_id)
    if row is None or item.lead_id != lead.id or not row.outgoing or row.state != "failed":
        raise channels.Refused("no_retry", "That message is not waiting to be sent again.")
    adapter = channels.adapter_for(settings, "email")
    if blocked := channels.why_not(db, lead, adapter, protector.decrypt(lead.email_enc)):
        raise blocked
    if not adapter.queued:
        raise channels.Refused("no_email", "Real email is switched off on this server.")
    row.state, row.reason, item.status = "queued", "", "sending"
    audit.append(db, settings.audit_key, "channel.retried", actor_id=user.id, lead_id=lead.id,
                 detail=f"email interaction={item.id}")
    wake.set()


def mail_of(db: Session, interaction_id: int) -> MailItem | None:
    return db.scalar(select(MailItem).where(MailItem.interaction_id == interaction_id))


def _finish(db, settings, row: MailItem, item: Interaction, reason: str) -> None:
    row.state, row.reason = ("failed", reason) if reason else ("sent", "")
    item.status = "not sent" if reason else "sent"
    audit.append(db, settings.audit_key, "mail.failed" if reason else "mail.sent",
                 lead_id=item.lead_id, detail=f"{reason} interaction={item.id}".strip())


def recover(sessions, settings) -> None:
    """After a crash we cannot know whether a half-sent message went. A person decides."""
    with sessions() as db:
        for row in db.scalars(select(MailItem).where(MailItem.state == "sending")).all():
            _finish(db, settings, row, db.get(Interaction, row.interaction_id), "stopped")
        db.commit()


def send_waiting(sessions, settings, protector) -> int:
    """Send everything in the outbox. No database lock is held while talking to the server."""
    count = 0
    while True:
        with sessions() as db:
            row = db.scalar(select(MailItem).where(MailItem.outgoing, MailItem.state == "queued")
                            .order_by(MailItem.id).limit(1))
            if row is None:
                db.commit()
                return count
            item = db.get(Interaction, row.interaction_id)
            lead, adapter = db.get(Lead, item.lead_id), channels.adapter_for(settings, "email")
            address = protector.decrypt(lead.email_enc)
            # Checked again: the student may have written STOP a moment ago.
            if channels.why_not(db, lead, adapter, address) or not adapter.queued:
                _finish(db, settings, row, item, "blocked")
                db.commit()
                continue
            answers = db.scalar(
                select(MailItem.message_id).join(Interaction, Interaction.id == MailItem.interaction_id)
                .where(Interaction.lead_id == lead.id, MailItem.outgoing.is_(False))
                .order_by(MailItem.id.desc()).limit(1)) or ""
            row_id, text, message_id = row.id, item.body, row.message_id
            by, automatic = item.actor.full_name if item.actor else "", item.kind == "automatic"
            row.state = "sending"
            db.commit()
        reason = ""
        try:
            adapter.deliver(address, text, message_id, answers, by, automatic)
        except smtplib.SMTPAuthenticationError:
            reason = "login"
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError):
            reason = "address"
        except Exception as error:  # only the type: the text can hold the address
            log.warning("Email not sent: %s", type(error).__name__)
            reason = "server"
        with sessions() as db:
            row = db.get(MailItem, row_id)
            _finish(db, settings, row, db.get(Interaction, row.interaction_id), reason)
            db.commit()
        count += 1


# ---- inbox ----

def _state(db: Session, name: str) -> SystemState:
    row = db.get(SystemState, name)
    if row is None:
        row = SystemState(name=name, value=0)
        db.add(row)
    return row


def read_new(server: imaplib.IMAP4, sessions, settings, protector) -> int:
    """Take in mail that arrived since the last look. Nothing is marked as read, and mail
    from before EduCRM was connected is left alone."""
    ok, _count = server.select("INBOX", readonly=True)
    if ok != "OK":
        raise imaplib.IMAP4.error("no inbox")
    validity = int(server.response("UIDVALIDITY")[1][0])
    following = int(server.response("UIDNEXT")[1][0])
    with sessions() as db:
        epoch, last = _state(db, "uid_validity"), _state(db, "last_uid")
        if epoch.value != validity:  # first run, or the mailbox was rebuilt
            epoch.value, last.value = validity, following - 1
        start = last.value + 1
        db.commit()
    if start >= following:
        return 0
    _ok, found = server.uid("search", None, f"UID {start}:*")
    count = 0
    for uid in sorted(int(u) for u in (found[0] or b"").split())[:50]:
        if uid < start:  # "5:*" also returns the newest message when it is older
            continue
        _ok, parts = server.uid("fetch", str(uid), f"(BODY.PEEK[]<0.{READ_AT_MOST}>)")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), b"")
        with sessions() as db:
            try:
                with db.begin_nested():
                    handle(db, settings, protector, raw)
            except Exception as error:  # one odd email must not block the rest
                log.error("Email skipped: %s", type(error).__name__)
                audit.append(db, settings.audit_key, "mail.ignored", detail="unreadable")
            _state(db, "last_uid").value = uid
            db.commit()
        count += 1
    return count


def handle(db: Session, settings, protector, raw: bytes) -> None:
    """Put one email where it belongs. The caller commits."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    own_id = next(iter(mail_text.ids_in(str(message.get("Message-ID", "")))), "")
    if own_id and db.scalar(select(MailItem.id).where(MailItem.message_id == own_id)):
        return  # read before, or a copy of one that we sent
    earlier = mail_text.ids_in(f"{message.get('In-Reply-To', '')} {message.get('References', '')}")
    kind = mail_text.kind_of(message)

    def ignore(why):
        audit.append(db, settings.audit_key, "mail.ignored", detail=why)

    if kind == "bounce":
        # Believed only if it names an ID that we made up and sent to this student.
        for row in _ours(db, earlier + mail_text.ids_in(raw.decode("utf-8", "replace"))):
            _finish(db, settings, row, db.get(Interaction, row.interaction_id), "bounced")
            return
    if kind in ("bounce", "delay", "bulk"):
        return ignore(kind)
    senders = [a for _name, a in getaddresses([str(message.get("From", ""))]) if a]
    if len(senders) != 1 or not channels.valid_email(senders[0]):
        return ignore("no_sender")
    name = getaddresses([str(message["From"])])[0][0]

    # An answer to a message of ours, from that student's own address, is surely theirs.
    lead_id = None
    for row in _ours(db, earlier):
        lead = db.get(Lead, channels.current_id(db, db.get(Interaction, row.interaction_id).lead_id))
        if lead.email_hash == protector.email_hash(senders[0]):
            lead_id = lead.id
            break
    item = channels.take_in(
        db, settings, protector, "email", email=senders[0], name="" if "@" in name else name,
        text=mail_text.read(message, FOOTER), lead_id=lead_id, trusted=lead_id is not None,
        automatic=kind == "automatic")
    if kind == "automatic" and item is None:
        return ignore("automatic")
    db.add(MailItem(interaction_id=item.id if item else None, message_id=own_id or make_msgid(),
                    outgoing=False, state="received", reason="", verified=lead_id is not None))


def _ours(db: Session, ids: list[str]) -> list[MailItem]:
    if not ids:
        return []
    return list(db.scalars(select(MailItem).where(MailItem.outgoing, MailItem.message_id.in_(ids[:200]))
                           .order_by(MailItem.id.desc())))


# ---- the background worker ----

class Worker:
    """Two threads inside the CRM process, so that sending never waits for reading."""

    def __init__(self, sessions, settings, protector, every=20):
        self.args = (sessions, settings, protector)
        self.every, self.stopping, self.threads = every, threading.Event(), []
        self.checked_at, self.problem = None, ""

    def start(self) -> None:
        recover(self.args[0], self.args[1])
        self.threads = [threading.Thread(target=t, daemon=True) for t in (self._send, self._read)]
        for thread in self.threads:
            thread.start()

    def stop(self) -> None:
        self.stopping.set()
        wake.set()
        for thread in self.threads:
            thread.join(timeout=2)

    def _send(self) -> None:
        while not self.stopping.is_set():
            wake.clear()
            try:
                send_waiting(*self.args)
            except Exception as error:
                log.error("Outbox: %s", type(error).__name__)
            wake.wait(self.every)

    def _read(self) -> None:
        server = None
        while not self.stopping.is_set():
            try:
                server = server or connect_imap(self.args[1])
                read_new(server, *self.args)
                self.checked_at, self.problem = clock.now(), ""
            except Exception as error:
                log.warning("Inbox: %s", type(error).__name__)
                self.problem = "login" if server is None and isinstance(error, imaplib.IMAP4.error) \
                    else "server"
                server = None  # connect again next time
            self.stopping.wait(self.every)
