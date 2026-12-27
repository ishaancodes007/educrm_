"""Dates and times as people in the office say them, in Indian time."""
from datetime import date, datetime, timedelta

from . import clock


def to_ist(moment: datetime) -> datetime:
    return moment + timedelta(hours=5, minutes=30)


def at(moment: datetime) -> str:
    """3:02 pm"""
    local = to_ist(moment)
    return f"{local.hour % 12 or 12}:{local:%M} {'am' if local.hour < 12 else 'pm'}"


def day(value: date) -> str:
    """27 Dec"""
    return f"{value.day} {value:%b}"


def long_day(value: date) -> str:
    """Today, 27 December"""
    near = {0: "Today, ", 1: "Yesterday, "}.get((clock.today() - value).days, "")
    year = f" {value.year}" if value.year != clock.today().year else ""
    return f"{near}{value.day} {value:%B}{year}"


def near_day(value: date) -> str:
    """today, yesterday or 25 Dec"""
    return {0: "today", 1: "yesterday"}.get((clock.today() - value).days, day(value))


def when(moment: datetime) -> str:
    """27 Dec, 3:02 pm"""
    return f"{day(to_ist(moment))}, {at(moment)}"


def late_by(due: date) -> str:
    days = (clock.today() - due).days
    return f"{days} day{'' if days == 1 else 's'} late"


def duration(minutes: float | None) -> str:
    if minutes is None:
        return "none yet"
    minutes = round(minutes)
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        return f"{minutes // 60} h {minutes % 60} min"
    return f"{minutes / 1440:.1f} days"


def first_name(full_name: str) -> str:
    """For button labels. Initials alone would read oddly, so then the full name."""
    first = full_name.split(" ")[0]
    return full_name if len(first) < 3 or first.endswith(".") or first.startswith("[") else first


def rupees(amount: int) -> str:
    """Indian grouping: 1,10,000"""
    text = str(amount)
    head, tail = text[:-3], text[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return tail
