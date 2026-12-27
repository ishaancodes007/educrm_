"""The course sheet: the only facts that AI drafts and the public page may state.

The manager edits it. It is also written to a small file, because the public
site's process is not allowed to read the database.
"""
import json
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .models import SheetItem, User
from .scrub import scrub

log = logging.getLogger("educrm")
PER_COURSE = {"fee": "Fee", "eligibility": "Who can apply", "last_date": "Last date to apply"}
OFFICE = {"hostel": "Hostel", "scholarship": "Scholarships and discounts", "other": "Anything else"}
LONGEST = 300


def read(db: Session, settings) -> dict:
    """{"courses": {name: {field: text}}, "office": {field: text}}, with every field present."""
    saved = {(i.course, i.field): i.text for i in db.scalars(select(SheetItem))}
    return {"courses": {c: {f: saved.get((c, f), "") for f in PER_COURSE} for c in settings.courses},
            "office": {f: saved.get(("", f), "") for f in OFFICE}}


def save(db: Session, settings, course: str, field: str, text: str) -> bool:
    text = " ".join(scrub(text, LONGEST).split())
    row = db.get(SheetItem, (course, field)) or SheetItem(course=course, field=field, text="")
    changed, row.text = row.text != text, text
    db.add(row)
    return changed


def path(settings) -> Path:
    return Path(settings.database_url.removeprefix("sqlite:///")).with_name("course_sheet.json")


def export(settings, sheet: dict, demo: bool) -> None:
    """Hand the sheet to the public site. Replaced in one step, so it is never half written."""
    target = path(settings)
    partial = target.with_suffix(".tmp")
    partial.write_text(json.dumps(sheet | {"demo": demo}, ensure_ascii=False), encoding="utf-8")
    os.replace(partial, target)


def from_file(settings) -> dict:
    """For the public site. If the file is missing or odd, the page says "Ask us"."""
    try:
        saved = json.loads(path(settings).read_text(encoding="utf-8"))
        courses, office = dict(saved["courses"]), dict(saved["office"])
        return {"courses": {c: {f: str(dict(courses.get(c, {})).get(f, "")) for f in PER_COURSE}
                            for c in settings.courses},
                "office": {f: str(office.get(f, "")) for f in OFFICE}, "demo": bool(saved.get("demo"))}
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("No readable course sheet for the public site")
        return {"courses": {c: dict.fromkeys(PER_COURSE, "") for c in settings.courses},
                "office": dict.fromkeys(OFFICE, ""), "demo": False}


def facts(sheet: dict, course: str, asked: str = "") -> list[str]:
    """What may be said to a student of this course, or who names another one."""
    lines = []
    for name, fields in sheet["courses"].items():
        if name == course or name.lower() in asked.lower():
            lines += [f"{name}, {PER_COURSE[f].lower()}: {text}" for f, text in fields.items() if text]
    return lines + [f"{OFFICE[f]}: {text}" for f, text in sheet["office"].items() if text]


def add(app: FastAPI, crm) -> None:
    settings = crm.settings

    @app.get("/courses")
    def courses(request: Request, user: User = Depends(crm.current_user),
                db: Session = Depends(crm.get_db)):
        sheet = read(db, settings)
        db.commit()
        return crm.page(request, "courses.html", user=user, sheet=sheet, fields=PER_COURSE,
                        office_fields=OFFICE, longest=LONGEST, demo=crm.is_demo(db),
                        done=request.query_params.get("done") == "1")

    @app.post("/courses")
    async def change(request: Request, user: User = Depends(crm.current_user),
                     db: Session = Depends(crm.get_db)):
        form = await request.form()
        if user.role != "manager":
            crm.record(db, "courses.refused", actor_id=user.id, detail="not_permitted")
            db.commit()
            return crm.message(request, 403, "Only the manager changes the course sheet",
                               "Ask your manager to correct a fee or a date.", user)
        changed = 0
        # Only the known names are looked up, never whatever was sent.
        wanted = [(c, f, f"c{n}-{f}") for n, c in enumerate(settings.courses) for f in PER_COURSE]
        for course, field, name in wanted + [("", f, f"office-{f}") for f in OFFICE]:
            if isinstance(form.get(name), str):
                changed += save(db, settings, course, field, form[name])
        if changed:
            audit.append(db, settings.audit_key, "courses.changed", actor_id=user.id,
                         detail=f"fields={changed}")
        db.flush()
        sheet, demo = read(db, settings), crm.is_demo(db)
        db.commit()
        export(settings, sheet, demo)
        return RedirectResponse("/courses?done=1", status_code=303)
