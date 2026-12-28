"""When OpenAlgo could not run in market hours, because the computer slept, and saying so.

A closed lid sleeps the computer whatever keeps it awake, and nothing is traded or watched
meanwhile. The clock that ticks every minute shows it afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as clock_time

from database import trade_desk_db
from utils.trading_calendar import is_trading_day

#: Longer than this between two ticks of a clock that ticks every minute is an absence.
LONGEST_GAP = timedelta(minutes=3)
_OPENS, _CLOSES = clock_time(9, 15), clock_time(15, 30)


@dataclass(slots=True)
class Clock:
    """The ticks of one recurring job. Times are IST wall times."""

    seen: datetime | None = None
    away_since: datetime | None = None
    back_at: datetime | None = None

    def tick(self, now: datetime) -> tuple[datetime, datetime] | None:
        """An absence that is over, told once.

        A sleeping computer wakes for seconds at a time, so it is over only at the second tick in
        a row.
        """
        last, self.seen = self.seen, now
        if last is not None and now - last > LONGEST_GAP:
            self.away_since, self.back_at = self.away_since or last, now
            return None
        if self.away_since is None or self.back_at is None:
            return None
        ended = (self.away_since, self.back_at)
        self.away_since = self.back_at = None
        return ended


def market_part(day: date, since: datetime, until: datetime) -> tuple[datetime, datetime] | None:
    """The part of an absence in the market hours of the day it ended on, or None."""
    if not is_trading_day(day):
        return None
    start = max(since, datetime.combine(day, _OPENS))
    end = min(until, datetime.combine(day, _CLOSES))
    return (start, end) if end - start > LONGEST_GAP else None


def tell(since: datetime, until: datetime, now: datetime) -> None:
    """Tell each trader with a strategy on that nothing was traded or watched meanwhile."""
    missed = market_part(until.date(), since, until)
    if missed is None:
        return
    start, end = (at.strftime("%H:%M") for at in missed)
    words = (
        f"Your computer was asleep from {start} to {end}, so no trade was opened and no stop loss "
        "was watched. In market hours keep the lid open and the charger connected."
    )
    for user_id in trade_desk_db.users_with_runs():
        trade_desk_db.add_event(user_id, None, "problem", words, now)


__all__ = ["LONGEST_GAP", "Clock", "market_part", "tell"]
