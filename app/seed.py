"""Fill the database with synthetic data: python -m app.seed [--reset]"""
import argparse
import random
from datetime import timedelta

from sqlalchemy import func, select

from . import clock
from .config import COURSES, Settings, load_settings
from .db import make_engine, make_session_factory
from .models import Base, Lead, LeadDetail, Team, User
from .protect import Protector
from .security import hash_password
from .workflow import OPEN

FIRST = ("Aarav Aditi Arjun Diya Ishaan Kavya Kiran Meera Neha Nikhil Priya Rahul "
         "Riya Rohan Sana Siddharth Sneha Tanvi Varun Zoya").split()
LAST = ("Bose Chopra Das Gupta Iyer Jain Kapoor Khan Kulkarni Menon Mishra Nair "
        "Patel Rao Reddy Sharma Shetty Singh Thomas Verma").split()
CITIES = "Ahmedabad Bengaluru Chennai Delhi Hyderabad Jaipur Kochi Mumbai Pune Surat".split()
# Repeats make the early stages more common.
STAGES = (["New"] * 6 + ["Contacted"] * 6 + ["Counselled"] * 4 + ["Applied"] * 3 + ["Paid"]
          + ["Enrolled"] * 2 + ["Dropped"] * 2)

# username, display name, role, team number (None = all teams)
STAFF = [
    ("manager", "Maya Manager", "manager", None),
    ("lead1", "Lata Lead", "team_lead", 1),
    ("lead2", "Lalit Lead", "team_lead", 2),
    ("counsellor1", "Counsellor One", "counsellor", 1),
    ("counsellor2", "Counsellor Two", "counsellor", 1),
    ("counsellor3", "Counsellor Three", "counsellor", 1),
    ("counsellor4", "Counsellor Four", "counsellor", 2),
    ("counsellor5", "Counsellor Five", "counsellor", 2),
    ("counsellor6", "Counsellor Six", "counsellor", 2),
]


def synthetic_phone(n: int) -> str:
    # No Indian phone number begins with 0 after +91, so these cannot be real.
    return f"+91 00000 {n:05d}"


def synthetic_email(first: str, last: str, n: int) -> str:
    # example.com is reserved for examples (RFC 2606).
    return f"{first}.{last}{n}@example.com".lower()


def seed(settings: Settings, reset: bool = False, lead_count: int = 300) -> None:
    if len(settings.demo_password) < 12:
        raise SystemExit("Set DEMO_PASSWORD (12+ characters) in .env first.")
    engine = make_engine(settings.database_url)
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    protector = Protector(settings.encryption_key, settings.hash_key)
    rng = random.Random(42)

    with make_session_factory(engine)() as db:
        if db.scalar(select(func.count(User.id))):
            raise SystemExit("Already seeded. Use --reset to wipe everything (audit log too).")
        teams = [Team(name="Team North"), Team(name="Team South")]
        db.add_all(teams)
        db.flush()
        password_hash = hash_password(settings.demo_password)
        users = [
            User(username=username, full_name=name, role=role, password_hash=password_hash,
                 team_id=teams[team - 1].id if team else None)
            for username, name, role, team in STAFF
        ]
        db.add_all(users)
        db.flush()
        counsellors = [u for u in users if u.role == "counsellor"]
        for n in range(1, lead_count + 1):
            owner = counsellors[(n - 1) % len(counsellors)]
            first, last = rng.choice(FIRST), rng.choice(LAST)
            phone, email = synthetic_phone(n), synthetic_email(first, last, n)
            lead = Lead(
                full_name=f"{first} {last}", city=rng.choice(CITIES),
                course=rng.choice(COURSES), stage=rng.choice(STAGES),
                phone_enc=protector.encrypt(phone), phone_hash=protector.phone_hash(phone),
                email_enc=protector.encrypt(email), email_hash=protector.email_hash(email),
                team_id=owner.team_id, owner_id=owner.id,
                created_at=clock.now() - timedelta(days=rng.randrange(60)),
            )
            db.add(lead)
            db.flush()
            # Leads 8, 20, 32... are 17; some follow-ups are already overdue.
            db.add(LeadDetail(
                lead_id=lead.id, age=17 if n % 12 == 8 else 18 + n % 5, age_on=clock.today(),
                next_on=clock.today() + timedelta(days=rng.randrange(-2, 8))
                if lead.stage in OPEN else None))
        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Load synthetic demo data.")
    parser.add_argument("--reset", action="store_true", help="wipe the database first")
    args = parser.parse_args()
    settings = load_settings()
    seed(settings, reset=args.reset)
    print("Seeded 2 teams, 9 users and 300 leads.\n")
    print("Logins (all share DEMO_PASSWORD from .env):")
    for username, _name, role, team in STAFF:
        print(f"  {username:<12} {role:<11} {f'team {team}' if team else 'all teams'}")
    print(f"\nPassword: {settings.demo_password}")


if __name__ == "__main__":
    main()
