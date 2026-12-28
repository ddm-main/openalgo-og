"""Works out the list of a day that is over, for a day on which no scan ran.

It asks the same question a past test does: which stocks the saved filters
would have listed at each scan of that day, from the prices known by then. The
stocks' minutes come from what tests have saved, else from the broker, so it
runs in the background and the page reads how far it is. A swing list needs
only NSE's closing figures of the day before.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from apscheduler.triggers.date import DateTrigger

from database import stock_filter_db
from services.stock_filter import nse_daily, scan, swing
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.filters import KINDS, FilterConfig, FilterConfigError, Kind
from services.stock_filter.schedule import SWING_FROM
from services.trade_setups import day_lists, past_candles
from services.trade_setups.nse_checks import TestRefused
from services.trade_setups.past_test import Job
from services.trade_setups.request import MOST_DAYS, TestRequest, trading_days
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import prev_trading_day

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
    """The trader's day that is being worked out, or the one that could not be."""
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
            {
                **join.item,
                "joined_at": midnight + timedelta(minutes=join.minute),
                "removed": join.until is not None,
                "removed_at": None
                if join.until is None
                else midnight + timedelta(minutes=join.until),
            }
            for join in self.joined.values()
        ]
        missing = len(self.checks.no_prices)
        return rows, (self.looked_at - missing, missing)


def _swing_items(user_id: str, day: date) -> tuple[list[dict[str, Any]], tuple[int, int]]:
    """A day's swing rows, from the closing figures of the day before."""
    config, _enabled = scan.settings_for(user_id, "swing")
    _note(Progress(user_id, day, "Loading NSE's daily figures"))
    closed = prev_trading_day(day)
    back = sum(known >= closed for known in trading_days(MOST_DAYS + 1, now_ist()))
    with scan.claim("load") as won:
        if not won:
            raise scan.ScanError("OpenAlgo is loading or scanning stocks. Try again after it.")
        loaded = swing.load_for(config, [closed], back)
    rows, checked = swing.for_day(config, day, loaded)
    morning = datetime.combine(day, time.fromisoformat(SWING_FROM))
    return [{**row, "joined_at": morning} for row in rows], (checked, 0)


def _make_one(user_id: str, day: date, kind: Kind) -> str | None:
    """Work one list out and store it. Returns why it could not be, or None."""
    try:
        rows, counts = (
            _swing_items(user_id, day) if kind == "swing" else _DayJob(user_id, day).items()
        )
        stock_filter_db.save_past_list(user_id, day, rows, counts, stored(now_ist()), kind)
    except _KNOWN as error:
        return str(error)
    except Exception:
        logger.exception("The %s list of a past day could not be worked out", kind)
        return "The list could not be made because of a fault in OpenAlgo. The details are in its error log."
    return None


def _make(user_id: str, day: date) -> None:
    """Work out both lists of a day. Runs on a scheduler thread.

    One that was made on the day itself is what really happened, so it is not worked out again.
    """
    problems = []
    try:
        for kind in KINDS:
            found = stock_filter_db.get_list(user_id, day, kind)
            made = None if found is None else found["scanned_at"]
            if made is None or made.date() != day:
                problems.append(_make_one(user_id, day, kind))
    finally:
        words = " ".join(dict.fromkeys(problem for problem in problems if problem))
        _note(Progress(user_id, day, problem=words) if words else None)
        remove_all_scoped_sessions()


def start(user_id: str, day: date) -> bool:
    """Begin working out a day's lists. False while another is being made.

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
