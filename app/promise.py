"""Spot a day the student asked for: "call me on Saturday" -> that Saturday.

It only suggests. The counsellor decides whether to plan it.
"""
import re
from datetime import date, timedelta

_ABOUT = re.compile(r"\b(call|ring|phone|talk|speak|visit|come|coming|meet|free|available|"
                    r"reply|pay|submit|send|bring|apply|contact|message)\b", re.I)
_NOT = re.compile(r"\b(don'?t|do not|not|never|no|can'?t|cannot|stop)\b", re.I)
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                  r"mon|tue|wed|thu|thurs|fri|sat)\b", re.I)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_NAMED = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
                    r"[a-z]*\b", re.I)
_NUMERIC = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?\b")


def read(text: str, said_on: date) -> date | None:
    text = (text or "").replace("’", "'")
    if not _ABOUT.search(text) or _NOT.search(text):
        return None
    low = text.lower()
    if "day after tomorrow" in low:
        return said_on + timedelta(days=2)
    if "tomorrow" in low:
        return said_on + timedelta(days=1)
    found = _NAMED.search(text)
    if found:
        return _next(int(found[1]), _MONTHS.index(found[2].lower()) + 1, None, said_on)
    found = _NUMERIC.search(text)
    if found:
        return _next(int(found[1]), int(found[2]), found[3], said_on)
    found = _DAY.search(text)
    if found:
        ahead = (_DAYS.index(found[1].lower()[:3]) - said_on.weekday()) % 7
        return said_on + timedelta(days=ahead or 7)
    if "next week" in low:
        return said_on + timedelta(days=7)
    return None


def _next(day: int, month: int, year, said_on: date) -> date | None:
    """That date, this year or next; None if there is no such date or it is far off."""
    try:
        when = date(int(year) if year else said_on.year, month, day)
        if not year and when < said_on:
            when = date(said_on.year + 1, month, day)
    except ValueError:
        return None
    return when if said_on <= when <= said_on + timedelta(days=180) else None
