"""The time as the exchange has it."""

from calendar import monthrange
from datetime import date, datetime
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


def month_of(text: str | None) -> tuple[date, date]:
    """The first and the last day of a month written ``2026-12``.

    Raises:
        ValueError: When it is not a month.
    """
    first = date.fromisoformat(f"{text}-01")
    return first, first.replace(day=monthrange(first.year, first.month)[1])
