"""Today, the pipeline and finding a student: one page per question."""
import hashlib
import hmac
from collections import Counter
from datetime import timedelta
from statistics import median

from fastapi import Depends, FastAPI, Form, Path, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import access, attention, audit, automatic, channels, clock, given, mail, today, watch, words, workflow
from .models import Device, Interaction, Lead, LeadDetail, StageSince, Team, User

COLUMN = 5  # students per pipeline column: 25 names in all, like a list page
FOUND = 25


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def table(db, user, group, people):
        """Per counsellor or team: students by stage, open, late and conversion."""
        rows = {key: {"name": name, "stages": dict.fromkeys(workflow.STAGES, 0), "late": 0}
                for key, name in people}
        for key, stage, count in db.execute(
                access.visible_leads(user).with_only_columns(group, Lead.stage, func.count())
                .group_by(group, Lead.stage)):
            rows[key]["stages"][stage] = count
        late = (access.visible_leads(user).join(LeadDetail, LeadDetail.lead_id == Lead.id)
                .where(Lead.stage.in_(workflow.OPEN), LeadDetail.next_on < clock.today()))
        for key, count in db.execute(late.with_only_columns(group, func.count()).group_by(group)):
            rows[key]["late"] = count
        return {key: summed(row) for key, row in rows.items()}

    def summed(row):
        total, enrolled = sum(row["stages"].values()), row["stages"]["Enrolled"]
        return row | {"open": sum(row["stages"][s] for s in workflow.OPEN), "total": total,
                      "conversion": round(100 * enrolled / total, 1) if total else 0}

    def first_responses(db, user):
        """Median minutes from a student's first message to our first answer, per counsellor."""
        asked, waits = {}, {}
        items = db.execute(
            access.visible_leads(user).join(Interaction, Interaction.lead_id == Lead.id)
            .where(Interaction.channel != "walkin", Interaction.kind != "automatic")
            .with_only_columns(Lead.id, Lead.owner_id, Interaction.direction,
                               Interaction.created_at)
            .order_by(Interaction.created_at, Interaction.id))
        for lead_id, owner_id, direction, moment in items:
            if direction == "in":
                asked.setdefault(lead_id, moment)
            elif asked.get(lead_id):
                waits.setdefault(owner_id, []).append((moment - asked[lead_id]).total_seconds() / 60)
                asked[lead_id] = False  # answered: later messages do not count
        return {owner: median(minutes) for owner, minutes in waits.items()}

    def sources(db, user):
        """Students by the channel of their first contact."""
        first = (select(Interaction.lead_id, func.min(Interaction.id).label("id"))
                 .group_by(Interaction.lead_id).subquery())
        counts, enrolled = Counter(), Counter()
        for channel, stage in db.execute(
                access.visible_leads(user).outerjoin(first, first.c.lead_id == Lead.id)
                .outerjoin(Interaction, Interaction.id == first.c.id)
                .with_only_columns(Interaction.channel, Lead.stage)):
            label = channels.ADAPTERS[channel].label if channel else "Not recorded"
            counts[label] += 1
            enrolled[label] += stage == "Enrolled"
        return [(label, n, enrolled[label], round(100 * enrolled[label] / n, 1))
                for label, n in counts.most_common()]

    def email_state():
        """(what to say about real email, whether something is wrong)"""
        if crm.postman is None:
            return "Simulated", False
        if crm.postman.problem:
            return mail.REASONS[crm.postman.problem], True
        checked = crm.postman.checked_at
        return (f"Connected, last checked {words.at(checked)}" if checked else "Connecting"), False

    @app.get("/home")
    def home(request: Request, user: User = Depends(crm.current_user),
             db: Session = Depends(crm.get_db)):
        if user.role == "counsellor":
            queue = crm.queue(db, user)
            first = queue["rows"] or queue["urgent"]
            if not first:
                db.commit()
                return crm.page(request, "today_empty.html", user=user, queue=queue)
            lead, refusal = crm.open_lead(request, first[0]["id"], user, db, queue)
            return refusal or crm.lead_page(request, user, db, lead, queue=queue)

        reviews = len(access.open_reviews(db, user))
        findings = attention.findings(db, user, attention.find(db, user))
        promises = len(db.execute(given.waiting(db, user).with_only_columns(Lead.id)).all())
        demo = crm.is_demo(db)
        if user.role == "team_lead":
            queue = today.queue(db, settings, user, clock.today())
            people = [(c.id, c.full_name) for c in workflow.counsellors(db, user)]
            waits = first_responses(db, user)
            rows = [row | {"response": words.duration(waits.get(key))}
                    for key, row in table(db, user, Lead.owner_id, people).items()]
            rows.sort(key=lambda row: -row["late"])
            db.commit()
            return crm.page(request, "home_team.html", user=user, queue=queue, table=rows,
                            findings=findings, demo=demo,
                            stages=workflow.STAGES, counsellors=people, reviews=reviews, promises=promises)

        teams = [(t.id, t.name) for t in db.scalars(select(Team).order_by(Team.id))]
        rows = list(table(db, user, Lead.team_id, teams).values())
        everyone = summed({"name": "All teams", "late": sum(r["late"] for r in rows),
                           "stages": {s: sum(r["stages"][s] for r in rows)
                                      for s in workflow.STAGES}})
        track = workflow.STAGES[:-1]
        here = everyone["stages"]
        reached = [sum(here[s] for s in track[i:]) for i in range(len(track))]
        funnel = [(stage, n, round(100 * n / reached[0], 1) if reached[0] else 0, here[stage])
                  for stage, n in zip(track, reached)]
        week = clock.now() - timedelta(days=7)
        joined = access.visible_leads(user).with_only_columns(func.count())
        new = db.scalar(joined.where(Lead.created_at >= week))
        before = db.scalar(joined.where(Lead.created_at >= week - timedelta(days=7),
                                        Lead.created_at < week))
        held = db.scalar(access.visible_leads(user).join(LeadDetail, LeadDetail.lead_id == Lead.id)
                         .where(Lead.stage.in_(workflow.OPEN), workflow.held_sql())
                         .with_only_columns(func.count()))
        messages = automatic.state(db)
        ok, _count, _head, chain = audit.verify(db, settings.audit_key)
        found, unusual = sources(db, user), watch.unusual(db)
        db.commit()
        return crm.page(
            request, "home_manager.html", user=user, teams=rows, everyone=everyone, funnel=funnel,
            busiest=max(workflow.OPEN, key=lambda s: here[s]), new=new, before=before, held=held,
            sources=found, findings=findings, demo=demo, reviews=reviews, promises=promises, email=email_state(),
            messages=messages,
            unusual=len(unusual), ok=ok, chain=chain,
            devices=dict(db.execute(select(Device.status, func.count()).group_by(Device.status)).all()))

    @app.get("/queue")
    def queue_poll(request: Request, seen: str = Query("", max_length=12),
                   open_id: int = Query(0, alias="open", ge=0, le=2**63 - 1),
                   user: User = Depends(crm.polling_user), db: Session = Depends(crm.get_db)):
        """The counsellor's screen asks every few seconds whether the queue changed."""
        queue = crm.queue(db, user, seen) if user.role == "counsellor" else None
        db.commit()
        if queue is None:
            return Response(status_code=204)
        return crm.page(request, "_queue.html", queue=queue, open_id=open_id)

    def limited(request, db, user, label):
        """True if this would be one list page too many this hour."""
        seen = access.list_pages_last_hour(db, user)
        if label in seen or len(seen) < settings.list_pages_per_hour:
            return None
        crm.record(db, "list.refused", actor_id=user.id, detail=f"{label} rate_limit")
        db.commit()
        return crm.message(request, 429, "Hourly limit reached",
                           f"You can open {settings.list_pages_per_hour} different lists of students "
                           "per hour. Lists you already opened are still available.", user)

    crm.limited = limited  # other pages with student names use it too

    @app.get("/pipeline")
    def pipeline(request: Request, user: User = Depends(crm.current_user),
                 db: Session = Depends(crm.get_db)):
        refusal = limited(request, db, user, "page=pipeline")
        if refusal:
            return refusal
        moved = dict(db.execute(select(StageSince.lead_id, StageSince.at)).all())
        columns = {stage: [] for stage in workflow.STAGES}
        for row in db.execute(access.visible_leads(user).with_only_columns(
                Lead.id, Lead.full_name, Lead.course, Lead.stage, Lead.created_at)):
            since = moved.get(row.id, row.created_at)
            columns[row.stage].append((max((clock.now() - since).days, 0), row))
        shown = [(stage, len(columns[stage]),
                  sorted(columns[stage], key=lambda pair: (-pair[0], pair[1].id))[:COLUMN])
                 for stage in workflow.OPEN]
        ids = [str(row.id) for _stage, _n, rows in shown for _days, row in rows]
        crm.record_view(request, db, "list.view", user,
                        detail=f"page=pipeline ids={','.join(ids)}")
        db.commit()
        return crm.page(request, "pipeline.html", user=user, columns=shown,
                        enrolled=len(columns["Enrolled"]), dropped=len(columns["Dropped"]))

    @app.get("/attention/{rule}")
    def attention_list(request: Request, rule: str = Path(max_length=20),
                       user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        """The students behind one finding."""
        if rule not in attention.RULES:
            db.commit()
            return crm.message(request, 404, "No page here",
                               "Check the address, or start again from the top menu.", user)
        refusal = limited(request, db, user, f"page=attention-{rule}")
        if refusal:
            return refusal
        found = []
        for student in attention.find(db, user):
            why = next((w for w in student["why"] if w["rule"] == rule), None)
            if why:
                found.append(student | why)
        found.sort(key=lambda s: -s["weight"])
        crm.record_view(request, db, "list.view", user, detail=f"page=attention-{rule} ids="
                        + ",".join(str(s["id"]) for s in found[:FOUND]))
        db.commit()
        return crm.page(request, "attention.html", user=user, students=found[:FOUND],
                        total=len(found), title=attention.RULES[rule][len(found) != 1])

    @app.post("/find")
    def find(request: Request, name: str = Form("", max_length=60),
             user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        """Find a student by name. A POST, so nothing typed ends up in a URL."""
        name = " ".join(name.split())
        if len(name) < 2:
            db.commit()
            return crm.message(request, 400, "Type more of the name",
                               "Give at least two letters of the student's name.", user)
        # Each search is a list. The log gets a keyed hash, not what was typed.
        digest = hmac.new(settings.hash_key.encode(), f"find:{name.lower()}".encode(),
                          hashlib.sha256).hexdigest()[:8]
        refusal = limited(request, db, user, f"page=find-{digest}")
        if refusal:
            return refusal
        query = access.visible_leads(user).where(Lead.full_name.icontains(name, autoescape=True))
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = crm.list_rows(db, query.order_by(Lead.full_name, Lead.id).limit(FOUND))
        crm.record_view(request, db, "list.view", user,
                        detail=f"page=find-{digest} ids={','.join(str(r.id) for r in rows)}")
        db.commit()
        return crm.page(request, "found.html", user=user, leads=rows, total=total,
                        today=clock.today())
