"""Fill the database with synthetic data: python -m app.seed [--reset]"""
import argparse
import random
from datetime import timedelta

from sqlalchemy import delete, func, select

from . import automatic, clock, sheet
from .channels import ADAPTERS
from .config import COURSES, Settings, load_settings
from .db import make_engine, make_session_factory
from .models import (Base, ConsentRecord, Interaction, Lead, LeadDetail, GivenPromise, StageSince, StopFlag,
                     SystemState, Team, User)
from .protect import Protector
from .scrub import scrub
from .security import hash_password
from .seed_talk import SHEET, CALL_NOTES, FIRST_WORDS, PEOPLE, QUESTIONS, STORIES
from .workflow import OPEN, OTHER_WAYS

# First names, last names and cities that belong together. All people are invented.
REGIONS = [
    ("Sayali Omkar Mrunal Tejas Aditi Sanket", "Patil Deshmukh Jadhav Kulkarni Shinde", "Pune Nashik Nagpur"),
    ("Karthik Divya Aravind Nandini Pradeep", "Subramanian Murugan Iyer Selvam", "Chennai Madurai Coimbatore"),
    ("Anjali Vishnu Meera Jithin Sneha", "Menon Nair Pillai Kurian", "Kochi Thrissur Kozhikode"),
    ("Gurleen Manpreet Simran Jaskaran", "Gill Sandhu Dhillon Bains", "Ludhiana Amritsar Chandigarh"),
    ("Sourav Ananya Debjani Arnab Ritwik", "Ghosh Banerjee Dutta Mondal", "Kolkata Durgapur Siliguri"),
    ("Krishna Swathi Teja Harika Sai", "Reddy Rao Naidu Varma", "Hyderabad Vijayawada Warangal"),
    ("Ayaan Zoya Imran Nida Sameer", "Khan Ansari Qureshi Siddiqui", "Lucknow Bhopal Kanpur"),
    ("Priya Nikhil Shreya Harsh Kunal", "Sharma Gupta Mishra Verma Chauhan", "Delhi Jaipur Indore"),
    ("Dhruv Kinjal Parth Hetal", "Patel Shah Desai Joshi", "Ahmedabad Surat Vadodara"),
    ("Chaitra Suhas Pooja Vinay", "Gowda Hegde Shetty Bhat", "Bengaluru Mysuru Mangaluru"),
]
# Repeats make the early stages more common.
STAGES = (["New"] * 6 + ["Contacted"] * 6 + ["Counselled"] * 4 + ["Applied"] * 3 + ["Paid"]
          + ["Enrolled"] * 2 + ["Dropped"] * 2)

SOURCES = (["webform"] * 9 + ["walkin"] * 4 + ["call"] * 5 + ["whatsapp"] * 4 + ["webchat"] * 2)
# Days from today to the next action. Few are late: red should be rare.
DUE = [-2] + [-1] * 2 + [0] * 6 + [1, 1, 2, 2, 3, 3, 4, 5, 6, 7, 8, 9]

# username, display name, role, team number (None = all teams)
STAFF = [
    ("manager", "Sunita Rao", "manager", None),
    ("lead1", "Vikram Shetty", "team_lead", 1),
    ("lead2", "Farah Siddiqui", "team_lead", 2),
    ("counsellor1", "Asha Menon", "counsellor", 1),
    ("counsellor2", "Rohan Deshpande", "counsellor", 1),
    ("counsellor3", "Imran Qureshi", "counsellor", 1),
    ("counsellor4", "Kavitha Subramanian", "counsellor", 2),
    ("counsellor5", "Gurpreet Kaur", "counsellor", 2),
    ("counsellor6", "Ananya Ghosh", "counsellor", 2),
]


def synthetic_phone(n: int) -> str:
    # No Indian phone number begins with 0 after +91, so these cannot be real.
    return f"+91 00000 {n:05d}"


def synthetic_email(first: str, last: str, n: int) -> str:
    # .example is reserved and never belongs to anyone (RFC 2606).
    return f"{first}.{last}{n}@mail.example".lower()


def seed(settings: Settings, reset: bool = False, lead_count: int = 300,
         talk: bool = True) -> None:
    """`talk` adds conversations; most tests start without them."""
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
            firsts, lasts, cities = (part.split() for part in rng.choice(REGIONS))
            first, last = rng.choice(firsts), rng.choice(lasts)
            phone, email = synthetic_phone(n), synthetic_email(first, last, n)
            lead = Lead(
                full_name=f"{first} {last}", city=rng.choice(cities),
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
                next_on=clock.today() + timedelta(days=rng.choice(DUE))
                if lead.stage in OPEN else None))
        if talk:
            add_talk(db, protector, rng)
            add_stories(db)
            add_promises(db)
            db.add(SystemState(name="demo_data", value=1))
            for course, field, text in SHEET:
                sheet.save(db, settings, course, field, text)
            for name in ("all", "enquiry", "missed_call"):  # off in a new office
                automatic.switch(db, settings, name, True)
            student = db.get(Lead, settings.email_test_student)
            mine = [a for a in settings.email_allowlist if a != "*"]
            if student and mine:  # the owner's own address, from .env
                address = mine[0]
                student.email_enc = protector.encrypt(address)
                student.email_hash = protector.email_hash(address)
        db.commit()
        if talk:
            sheet.export(settings, sheet.read(db, settings), demo=True)


def add_talk(db, protector: Protector, rng: random.Random) -> None:
    """Conversations that fit each student's stage, ending in the recent past."""
    now = clock.now()
    for lead in db.scalars(select(Lead).order_by(Lead.id)).all():
        if lead.id in PEOPLE:
            lead.full_name, lead.city, no_email = PEOPLE[lead.id]
            email = "" if no_email else synthetic_email(*lead.full_name.replace(".", "").split()[:2],
                                                        lead.id)
            lead.email_enc, lead.email_hash = protector.encrypt(email), protector.email_hash(email)
        detail = db.get(LeadDetail, lead.id)
        depth = min(OPEN.index(lead.stage) if lead.stage in OPEN else 3, 3)
        featured = lead.id in (1, 7)
        if featured:  # the first two in counsellor1's queue
            lead.stage, depth, lead.course = "Contacted", 1, "MBA"
            detail.next_on = clock.today() - timedelta(days=2 if lead.id == 1 else 1)

        if lead.stage == "New":  # new students joined recently
            lead.created_at = now - timedelta(days=rng.randrange(1, 9))
        moment = lead.created_at = min(_office_hours(lead.created_at, rng), now - timedelta(hours=20))
        source = "webform" if featured else rng.choice(SOURCES)
        says = [(source, "in", rng.choice(FIRST_WORDS[source]), "received")]
        if source == "webform" or rng.random() < 0.6:
            db.add(ConsentRecord(lead_id=lead.id, kind="contact", given=True, created_at=moment,
                                 how=source if source in OTHER_WAYS else "call"))
        minor = detail.age is not None and detail.age < 18
        if minor and depth and lead.id != 8:
            db.add(ConsentRecord(lead_id=lead.id, kind="guardian", given=True, how="form",
                                 created_at=moment + timedelta(minutes=5)))
        questions = rng.sample(QUESTIONS, 3)
        for step in range(depth if not (minor and lead.id == 8) else 0):
            outcome = "Counselled" if step else rng.choice(["No answer", "Call back later"])
            if step == 2:
                outcome = "Not interested" if lead.stage == "Dropped" else "Will apply"
            says.append(("call", "out", rng.choice(CALL_NOTES[outcome]), outcome))
            channel, asks, answer = questions[step]
            if rng.random() < 0.7 and not (channel == "email" and not protector.decrypt(lead.email_enc)):
                says += [(channel, "in", asks, "received"),
                         (channel, "out", answer, "Counselled" if channel == "call" else "delivered")]
        if featured:
            says = says[:2] + [("whatsapp", "in", QUESTIONS[0 if lead.id == 1 else 4][1], "received")]

        times = [moment]
        for _channel, direction, *_rest in says[1:]:
            gap = rng.choice([12, 25, 40, 95, 180]) if direction == "out" else rng.randrange(60, 2880)
            times.append(times[-1] + timedelta(minutes=gap))
        if len(says) > 2:  # the latest talk was in the past few days, not weeks ago
            shift = now - timedelta(minutes=rng.randrange(1100, 6000)) - times[-1]
            times[2:] = [max(t + shift, times[1] + timedelta(minutes=i))
                         for i, t in enumerate(times[2:], 1)]
        times = [min(t, now - timedelta(minutes=18 + len(says) - i)) for i, t in enumerate(times)]
        if featured:
            times[1] = max(times[1], now - timedelta(days=3))
            times[2] = now - timedelta(minutes=40 if lead.id == 1 else 65)

        for (channel, direction, body, status), moment in zip(says, times):
            db.add(Interaction(
                lead_id=lead.id, channel=channel, direction=direction, body=scrub(body),
                kind=ADAPTERS[channel].kind, status="recorded" if channel == "walkin" else status,
                simulated=ADAPTERS[channel].simulated, created_at=moment,
                actor_id=lead.owner_id if direction == "out" or channel == "walkin" else None,
                from_hash=lead.phone_hash if direction == "in" else ""))
        db.flush()


def add_promises(db) -> None:
    """One waits for the team lead, one is approved. Both are on the course sheet."""
    lead_of = {u.team_id: u.id for u in db.scalars(select(User).where(User.role == "team_lead"))}
    for lead_id, text, amount, state, days in (
            (97, "Her brother is in second year. 10% of tuition", 21_500, "waiting", 1),
            (100, "88% in class 12. 25% of tuition", 53_750, "approved", 6)):
        lead = db.get(Lead, lead_id)
        if lead is None:
            continue
        made = clock.now() - timedelta(days=days)
        db.add(GivenPromise(
            lead_id=lead.id, kind="discount", text=text, amount=amount, state=state, made_by=lead.owner_id,
            ends_on=clock.today() + timedelta(days=14), made_at=made,
            decided_by=lead_of[lead.team_id] if state == "approved" else None,
            decided_at=made + timedelta(hours=3) if state == "approved" else None))


def add_stories(db) -> None:
    """New students got a first answer, and a few of each counsellor's need attention."""
    now = clock.now()

    def say(lead, days, channel, direction, body, status):
        moment = now - timedelta(days=days)
        if days >= 1:  # at a time when people write, a little different for everyone
            moment = moment.replace(hour=6, minute=0) + timedelta(minutes=lead.id * 37 % 400)
        db.add(Interaction(
            lead_id=lead.id, channel=channel, direction=direction, body=scrub(body),
            kind=ADAPTERS[channel].kind, status=status, simulated=ADAPTERS[channel].simulated,
            created_at=min(moment, now), actor_id=lead.owner_id if direction == "out" else None,
            from_hash=lead.phone_hash if direction == "in" else ""))

    told = {i for _rule, ids, *_rest in STORIES for i in ids}
    for lead in db.scalars(select(Lead).order_by(Lead.id)).all():
        if lead.stage == "New" and lead.id not in told and lead.id not in PEOPLE:
            first = db.scalar(select(func.max(Interaction.created_at))
                              .where(Interaction.lead_id == lead.id))
            say(lead, max((now - first).days - 1, 0), "sms", "out",
                "Thank you for writing to us. I will call you this week.", "delivered")
        elif lead.stage == "Applied":  # a few days ago, so most are not late yet
            db.add(StageSince(lead_id=lead.id, at=now - timedelta(days=lead.id % 6)))
    for rule, ids, stage, stage_days, talk in STORIES:
        for lead_id in ids:
            lead = db.get(Lead, lead_id)
            if lead is None:  # a small seed
                continue
            lead.stage, detail = stage, db.get(LeadDetail, lead_id)
            detail.age = max(detail.age, 18)
            detail.next_on = detail.next_on or clock.today() + timedelta(days=1)
            db.execute(delete(Interaction).where(Interaction.lead_id == lead_id))
            lead.created_at = min(lead.created_at, now - timedelta(days=max(t[0] for t in talk) + 1))
            for line in talk:
                say(lead, *line)
            row = db.get(StageSince, lead_id) or StageSince(lead_id=lead_id)
            row.at = now - timedelta(days=stage_days)
            db.add(row)
            if rule == "stop":
                db.add(StopFlag(lead_id=lead_id, created_at=now - timedelta(days=1)))
    db.flush()


def _office_hours(moment, rng: random.Random):
    """The same day, between 9:30 am and 6:30 pm in India."""
    return moment.replace(hour=4, minute=0, second=0) + timedelta(minutes=rng.randrange(540))


def main() -> None:
    parser = argparse.ArgumentParser(description="Load synthetic demo data.")
    parser.add_argument("--reset", action="store_true", help="wipe the database first")
    args = parser.parse_args()
    settings = load_settings()
    seed(settings, reset=args.reset)
    print("Seeded 2 teams, 9 users and 300 students. Every person and number is synthetic.\n")
    print("Logins (all share DEMO_PASSWORD from .env):")
    for username, _name, role, team in STAFF:
        print(f"  {username:<12} {role:<11} {f'team {team}' if team else 'all teams'}")
    print(f"\nPassword: {settings.demo_password}")


if __name__ == "__main__":
    main()
