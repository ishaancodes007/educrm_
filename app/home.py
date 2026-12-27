"""Each role's home page: what to do today, or how things stand."""
from datetime import timedelta

from fastapi import Depends, FastAPI, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import access, audit, clock, workflow
from .models import Device, Lead, LeadDetail, Team, User

ROWS = 25


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    def due_rows(db, user, before):
        """Open leads due before a date, oldest first. Names count towards the
        list limit, like a page of the lead list."""
        query = (access.visible_leads(user).join(LeadDetail, LeadDetail.lead_id == Lead.id)
                 .where(Lead.stage.in_(workflow.OPEN), LeadDetail.next_on < before))
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        seen = access.list_pages_last_hour(db, user)
        if total and "page=home" not in seen and len(seen) >= settings.list_pages_per_hour:
            crm.record(db, "list.refused", actor_id=user.id, detail="page=home rate_limit")
            return total, None
        rows = db.execute(
            query.join(User, User.id == Lead.owner_id)
            .with_only_columns(Lead.id, Lead.full_name, Lead.course, Lead.stage, Lead.owner_id,
                               User.full_name.label("owner"), LeadDetail.next_on)
            .order_by(LeadDetail.next_on, Lead.id).limit(ROWS)).all()
        crm.record(db, "list.view", actor_id=user.id,
                   detail=f"page=home ids={','.join(str(r.id) for r in rows)}")
        return total, rows

    def stage_counts(db, user, group):
        """{group value: {stage: count}} over the leads this user may see."""
        table = {}
        rows = db.execute(access.visible_leads(user)
                          .with_only_columns(group, Lead.stage, func.count())
                          .group_by(group, Lead.stage))
        for key, stage, count in rows:
            table.setdefault(key, dict.fromkeys(workflow.STAGES, 0))[stage] = count
        return table

    def with_totals(counts):
        total = sum(counts.values())
        enrolled = counts["Enrolled"]
        return {"counts": counts, "total": total,
                "conversion": round(100 * enrolled / total, 1) if total else 0}

    @app.get("/home")
    def home(request: Request, user: User = Depends(crm.current_user),
             db: Session = Depends(crm.get_db)):
        today = clock.today()
        context = {"user": user, "today": today, "stages": workflow.STAGES}
        if user.role == "counsellor":
            total, rows = due_rows(db, user, today + timedelta(days=1))
            name = "home_counsellor.html"
            context |= {"total": total, "rows": rows}
        elif user.role == "team_lead":
            total, rows = due_rows(db, user, today)
            people = workflow.counsellors(db, user)
            table = stage_counts(db, user, Lead.owner_id)
            empty = dict.fromkeys(workflow.STAGES, 0)
            name = "home_team.html"
            context |= {
                "total": total, "rows": rows, "reviews": len(access.open_reviews(db, user)),
                "counsellors": [(c.id, c.full_name) for c in people],
                "pipeline": [(c.full_name, with_totals(table.get(c.id, empty))) for c in people]}
        else:
            table = stage_counts(db, user, Lead.team_id)
            teams = db.scalars(select(Team).order_by(Team.id)).all()
            empty = dict.fromkeys(workflow.STAGES, 0)
            everyone = {s: sum(t[s] for t in table.values()) for s in workflow.STAGES}
            open_leads = access.visible_leads(user).join(
                LeadDetail, LeadDetail.lead_id == Lead.id).where(Lead.stage.in_(workflow.OPEN))
            minors = db.scalars(open_leads.where(LeadDetail.age < workflow.ADULT)
                                .with_only_columns(Lead.id)).all()
            ok, _count, _head, chain = audit.verify(db, settings.audit_key)
            name = "home_manager.html"
            context |= {
                "pipeline": [(t.name, with_totals(table.get(t.id, empty))) for t in teams]
                            + [("All teams", with_totals(everyone))],
                "overdue": db.scalar(select(func.count()).select_from(
                    open_leads.where(LeadDetail.next_on < today).subquery())),
                "held": sum(workflow.held_for_guardian(db, i) for i in minors),
                "reviews": len(access.open_reviews(db, user)), "ok": ok, "chain": chain,
                "devices": dict(db.execute(select(Device.status, func.count())
                                           .group_by(Device.status)).all())}
        db.commit()
        return crm.page(request, name, **context)
