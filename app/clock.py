"""One place for the current time, so tests can move it."""
from datetime import datetime, timezone


def now() -> datetime:
    """Current UTC time, without tzinfo (SQLite does not keep it)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
