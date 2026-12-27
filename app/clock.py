"""One place for the current time, so tests can move it."""
from datetime import date, datetime, timedelta, timezone


def now() -> datetime:
    """Current UTC time, without tzinfo (SQLite does not keep it)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today() -> date:
    """Today's date in India, where the counsellors work."""
    return (now() + timedelta(hours=5, minutes=30)).date()
