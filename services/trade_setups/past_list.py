"""Works out the list of a day that is over, for a day on which no scan ran.

It asks the same question a past test does: which stocks the saved filters
would have listed at each scan of that day, from the prices known by then. The
stocks' minutes come from what tests have saved, else from the broker, so it
runs in the background and the page reads how far it is.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from apscheduler.triggers.date import DateTrigger

from database import stock_filter_db
from services.stock_filter import nse_daily, scan
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.filters import FilterConfig, FilterConfigError
from services.trade_setups import day_lists, past_candles
from services.trade_setups.nse_checks import TestRefused
from services.trade_setups.past_test import Job
from services.trade_setups.request import MOST_DAYS, TestRequest, trading_days
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger

logger = get_logger(__name__)

#: Refusals whose own words tell the trader what to do.
_KNOWN = (
    TestRefused,
    past_candles.CandlesUnavailable,
    nse_daily.NseDataError,
    scan.ScanError,
    FilterConfigError,
)


@dataclass(frozen=True, slots=True)
class Progress:
    """The list being worked out, or why the last one could not be."""

    user_id: str
    day: date
    stage: str = "Starting"
    done: int = 0
    total: int = 0
    problem: str | None = None

    @property
    def running(self) -> bool:
        return self.problem is None


_lock = threading.Lock()
_latest: Progress | None = None


def _note(progress: Progress | None) -> None:
    global _latest
    with _lock:
        _latest = progress


def progress_of(user_id: str) -> Progress | None:
    """The trader's list that is being worked out, or the one that could not be."""
    found = _latest
    return found if found is not None and found.user_id == user_id else None


class _DayJob(Job):
    """A past test's own way of making a day's list, without the trades."""

    def __init__(self, user_id: str, day: date) -> None:
        super().__init__(0, user_id, TestRequest({}, 1, (), 0.0, last_day=day))
        self.day = day
        self.joined: Mapping[str, day_lists.Join] = {}
        self.looked_at = 0

    def progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        _note(Progress(self.user_id, self.day, stage, done, total))

    def _listed(
        self,
        config: FilterConfig,
        by_day: Mapping[date, Mapping[str, day_lists.Candidate]],
        spans: Mapping[str, tuple[date, date]],
    ) -> dict[date, dict[str, day_lists.Join]]:
        if self.day not in by_day:
            raise TestRefused("NSE's figures for that day could not be loaded. Try again later.")
        self.looked_at = len(spans)
        lists = super()._listed(config, by_day, spans)
        self.joined = lists[self.day]
        return lists

    def items(self) -> tuple[list[dict[str, Any]], tuple[int, int]]:
        """The day's rows, and how many stocks were checked and could not be."""
        self._filtered([self.day])
        midnight = datetime.combine(self.day, datetime.min.time())
        rows = [
            {**join.item, "joined_at": midnight + timedelta(minutes=join.minute)}
            for join in self.joined.values()
        ]
        missing = len(self.checks.no_prices)
        return rows, (self.looked_at - missing, missing)


def _make(user_id: str, day: date) -> None:
    """Work the list out and store it. Runs on a scheduler thread."""
    problem = None
    try:
        rows, counts = _DayJob(user_id, day).items()
        stock_filter_db.save_past_list(user_id, day, rows, counts, stored(now_ist()))
    except _KNOWN as error:
        problem = str(error)
    except Exception:
        logger.exception("The list of a past day could not be worked out")
        problem = "The list could not be made because of a fault in OpenAlgo. The details are in its error log."
    finally:
        _note(None if problem is None else Progress(user_id, day, problem=problem))
        remove_all_scoped_sessions()


def start(user_id: str, day: date) -> bool:
    """Begin working out a day's list. False while another is being made.

    Raises:
        ScanError: When the day is not a past trading day that can be worked out.
    """
    from services.strategy_module import scheduler

    global _latest
    known = trading_days(MOST_DAYS, now_ist())
    if day not in known:
        raise scan.ScanError(
            f"Choose a trading day that is over, from {known[0]:%d %b %Y} to {known[-1]:%d %b %Y}."
        )
    with _lock:
        if _latest is not None and _latest.running:
            return False
        _latest = Progress(user_id, day)
    try:
        scheduler.start().add_job(
            _make,
            trigger=DateTrigger(run_date=now_ist()),
            args=(user_id, day),
            id="stock-filter:past-list",
            name="List of a past day",
            replace_existing=True,
            misfire_grace_time=None,
        )
    except Exception:
        _note(None)
        raise
    return True
