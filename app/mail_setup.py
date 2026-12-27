"""Connect a real mailbox: python -m app.mail_setup

Asks for the address and app password, tries them, and saves them in .env.

    python -m app.mail_setup student 1     give student 1 a real test address of yours
    python -m app.mail_setup off           go back to simulated email

What you type stays on this computer. It is not shown on any page.
"""
import getpass
import sys

from sqlalchemy import select

from . import audit, channels, mail
from .config import ROOT, load_settings
from .devices import open_database
from .models import Lead
from .protect import Protector, normalize_email


def save(values: dict, target=None) -> None:
    """Replace or add settings in .env, and leave every other line alone."""
    target = target or ROOT / ".env"
    lines = target.read_text(encoding="utf-8").splitlines()
    for name, value in values.items():
        at = next((i for i, line in enumerate(lines) if line.partition("=")[0] == name), None)
        if at is None:
            lines.append(f"{name}={value}")
        else:
            lines[at] = f"{name}={value}"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_student(settings, lead_id: int, address: str) -> str | None:
    """Give a student this address. Returns what is wrong, or None."""
    if not channels.valid_email(address):
        return "That is not an email address."
    protector = Protector(settings.encryption_key, settings.hash_key)
    with open_database(settings)() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            return "There is no student with that ID."
        digest = protector.email_hash(address)
        if db.scalar(select(Lead.id).where(Lead.email_hash == digest, Lead.id != lead_id)):
            return "Another student already has that address."
        lead.email_enc, lead.email_hash = protector.encrypt(address.strip()), digest
        audit.append(db, settings.audit_key, "lead.email_changed", lead_id=lead_id,
                     detail="command_line")
        db.commit()
    return None


def connect(settings) -> None:
    print("Use a mailbox made only for EduCRM, not your personal one. For Gmail, turn on\n"
          "2-step verification, then make an app password: myaccount.google.com/apppasswords\n")
    address = normalize_email(input("EduCRM's email address: "))
    password = "".join(getpass.getpass("App password (nothing shows as you type): ").split())
    if not channels.valid_email(address) or not password:
        raise SystemExit("Give an address and an app password. Nothing was changed.")
    from dataclasses import replace
    trial = replace(settings, email_address=address, email_password=password)
    for name, attempt in (("Sending", mail.connect_smtp), ("Reading", mail.connect_imap)):
        try:
            attempt(trial)
            print(f"{name}: works.")
        except Exception as error:  # never the text: it can repeat what was typed
            raise SystemExit(f"{name} failed ({type(error).__name__}). Check the address, the app "
                             "password and your internet. Nothing was changed.")
    save({"EMAIL_ADDRESS": address, "EMAIL_PASSWORD": password})
    print("\nSaved in .env. Next: python -m app.mail_setup student 1")


def student(settings, lead_id: int) -> None:
    address = normalize_email(input(f"Your own test address for student {lead_id}: "))
    if address == settings.email_address:
        raise SystemExit("Use a different address from EduCRM's own. Nothing was changed.")
    if problem := set_student(settings, lead_id, address):
        raise SystemExit(f"{problem} Nothing was changed.")
    allowed = [a for a in settings.email_allowlist if a != address]
    save({"EMAIL_ALLOWLIST": ",".join([address, *allowed]), "EMAIL_TEST_STUDENT": lead_id})
    print(f"Student {lead_id} now has that address, and it is on the list of addresses that may get "
          "real email.\nThe demo data keeps it after a reset. Restart EduCRM.")


def main(argv=None) -> int:
    args, settings = argv if argv is not None else sys.argv[1:], load_settings()
    if not args:
        connect(settings)
    elif args == ["off"]:
        save({"EMAIL_ADDRESS": "", "EMAIL_PASSWORD": ""})
        print("Email is simulated again. Restart EduCRM.")
    elif len(args) == 2 and args[0] == "student" and args[1].isdecimal():
        student(settings, int(args[1]))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
