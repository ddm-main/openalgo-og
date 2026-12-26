"""The time as the exchange has it."""

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> datetime:
    return datetime.now(IST)


def stored(moment: datetime) -> datetime:
    """IST wall time without its zone, which is how these tables hold a time."""
    return moment.astimezone(IST).replace(tzinfo=None)


def iso(moment: datetime | None) -> str | None:
    """A stored time as the page reads it, with its zone back on."""
    return None if moment is None else moment.replace(tzinfo=IST).isoformat()
