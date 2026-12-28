"""Decides, once a minute, whether to load NSE's file, scan, or look again.

One recurring job reads what has been done and picks the next step, so a Mac
that slept through 9:30 scans when it wakes, and a failed step is tried again.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import time as clock_time
from typing import Any, Literal

from apscheduler.triggers.cron import CronTrigger

from database import stock_filter_db as store
from database import trade_desk_db
from services.stock_filter import delivery, nse_daily, price_bands, scan, swing
from services.stock_filter.clock import IST, now_ist, stored
from services.stock_filter.filters import (
    KINDS,
    FilterConfig,
    FilterConfigError,
    Kind,
    days_back,
)
from services.trade_desk import absences
from utils import keep_awake
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

Job = Literal["load", "scan", "recheck", "swing"]

TICK_JOB_ID = "stock-filter:tick"
RETRY_SCAN_AFTER = timedelta(minutes=2)
RETRY_LOAD_AFTER = timedelta(minutes=30)

#: When the swing list may be made. It needs no live price, so it is ready before the market opens.
SWING_FROM = "08:00"
SWING_UNTIL = "15:30"

#: When a computer must stay awake on a trading day: before the first scan until trades are closed.
AWAKE_FROM = "08:45"
AWAKE_UNTIL = "15:40"

#: When NSE's file was last asked for and what went wrong, for the retry gap
#: and the page. Written only by the job that holds the slot in ``scan.claim``.
_last_load: tuple[datetime, str | None] | None = None

#: Read and written only by the recurring job, which never runs twice at once.
_clock = absences.Clock()


def _at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, clock_time.fromisoformat(hhmm))


def scan_due(config: FilterConfig, today: dict[str, Any] | None, now: datetime) -> Job | None:
    """The scan step due now, if any. ``now`` and the list's times are IST wall times."""
    start = _at(now.date(), config.scan_time)
    # The clock ticks a few seconds into each minute, and the last minute counts.
    if not start <= now < _at(now.date(), config.last_entry_time) + timedelta(minutes=1):
        return None
    if today is None:
        return "scan"
    # A wait for the broker login ends with the login, not after a pause.
    failed = today["problem"] not in (None, scan.WAITING)
    if failed and now - today["attempted_at"] < RETRY_SCAN_AFTER:
        return None
    if today["scanned_at"] is None:
        return "scan"
    # Counted from the scan time, so updates keep to 10:30, 11:30 however long each one takes.
    every = timedelta(minutes=config.recheck_minutes)
    latest = start + (now - start) // every * every
    return "recheck" if today["checked_at"] < latest else None


def swing_due(today: dict[str, Any] | None, now: datetime) -> bool:
    """Whether today's swing list should be made now. It is made once."""
    if not _at(now.date(), SWING_FROM) <= now <= _at(now.date(), SWING_UNTIL):
        return False
    if today is None:
        return True
    return today["scanned_at"] is None and now - today["attempted_at"] >= RETRY_SCAN_AFTER


def days_needed(user_id: str, also: Kind | None = None) -> int:
    """The loaded trading days the trader's daily lists need.

    Args:
        user_id: The trader.
        also: A list whose filters count even when it is not made every day.
    """
    needed = [nse_daily.DAYS_NEEDED]
    for kind in KINDS:
        try:
            config, enabled = scan.settings_for(user_id, kind)
        except FilterConfigError:
            logger.exception("Stored %s filters cannot be read", kind)
            continue
        if enabled or kind == also:
            needed.append(days_back(config) + 1)
    return max(needed)


def _load_due(now: datetime, needed: int) -> bool:
    if _last_load is not None and now - _last_load[0] < RETRY_LOAD_AFTER:
        return False
    if price_bands.is_old(now):
        return True
    loaded = store.loaded_dates()
    return nse_daily.missing_dates(nse_daily.newest_expected(now), loaded, needed) or bool(
        delivery.missing(delivery.newest_days(loaded))
    )


def load_problem() -> str | None:
    return None if _last_load is None else _last_load[1]


def _load(needed: int) -> None:
    global _last_load
    problem: str | None = None
    try:
        nse_daily.load_missing(now_ist(), needed)
        delivery.load(delivery.newest_days(store.loaded_dates()))
        price_bands.current()
    except nse_daily.NseDataError as error:
        problem = str(error)
    except Exception:
        logger.exception("Loading NSE's daily files failed")
        problem = "NSE's figures could not be saved. The details are in OpenAlgo's error log."
    _last_load = (now_ist(), problem)


def run_job(job: Job, user_id: str, kind: Kind | None = None) -> None:
    """Run one step now, unless another is running. Used by the clock and by the page's buttons."""
    try:
        with scan.claim(job) as won:
            if not won:
                return
            if job == "load":
                _load(days_needed(user_id, kind))
            elif job == "swing":
                swing.make(user_id)
            else:
                scan.run_scan(user_id, first=job == "scan")
    except Exception:
        logger.exception("Stock filter step %s failed", job)
    finally:
        remove_all_scoped_sessions()


def _step_for(user_id: str, now: datetime, wants: set[str]) -> None:
    """What one trader's lists need now: NSE's figures, the swing list, then the intraday one."""
    if _load_due(now, days_needed(user_id)):
        run_job("load", user_id)
    if not is_trading_day(now.date()):
        return
    if "swing" in wants and swing_due(store.get_list(user_id, now.date(), "swing"), stored(now)):
        run_job("swing", user_id)
    if "stock" not in wants:
        return
    try:
        config, _enabled = scan.settings_for(user_id)
    except FilterConfigError:
        logger.exception("Stored stock filters cannot be read; the daily scan is skipped")
        return
    today = store.get_list(user_id, now.date())
    job = scan_due(config, today, stored(now))
    if job is None:
        return
    if scan.broker_logged_in(user_id):
        run_job(job, user_id)
    elif today is None or today["problem"] != scan.WAITING:
        store.record_failure(user_id, now.date(), scan.WAITING, stored(now))


def _keep_awake(now: datetime, daily: bool) -> None:
    """Keep the computer awake in market hours while a daily list or a strategy needs it."""
    at, day = stored(now), now.date()
    hours = _at(day, AWAKE_FROM) <= at <= _at(day, AWAKE_UNTIL) and is_trading_day(day)
    try:
        keep_awake.hold(hours and (daily or bool(trade_desk_db.users_with_runs())))
    except OSError:
        logger.exception("This computer could not be kept awake")


def _tell_absence(now: datetime) -> None:
    ended = _clock.tick(stored(now))
    if ended is not None:
        absences.tell(*ended, stored(now))


def tick() -> None:
    """The recurring job: the steps due for each trader who turned a daily list on."""
    try:
        now = now_ist()
        wants: dict[str, set[str]] = {}
        for kind in KINDS:
            for user_id in store.users_with_daily_scan(kind):
                wants.setdefault(user_id, set()).add(kind)
        _keep_awake(now, bool(wants))
        _tell_absence(now)
        for user_id, kinds in wants.items():
            _step_for(user_id, now, kinds)
    except Exception:
        logger.exception("Stock filter clock failed")
    finally:
        remove_all_scoped_sessions()


def start() -> None:
    """Add the clock to the strategy scheduler, which is already IST and always running."""
    from services.strategy_module import scheduler

    scheduler.start().add_job(
        tick,
        CronTrigger(second=5, timezone=IST),
        id=TICK_JOB_ID,
        name="Stock filter clock",
        replace_existing=True,
    )


def start_now(job: Job, user_id: str, kind: Kind | None = None) -> bool:
    """Hand a step to the scheduler's threads, so the request does not wait for it.

    Args:
        job: The step.
        user_id: The trader.
        kind: The list a load is for, when it is not made every day.

    Returns:
        False when a step is already running.
    """
    from services.strategy_module import scheduler

    if scan.running_job() is not None:
        return False
    scheduler.start().add_job(
        run_job,
        args=(job, user_id, kind),
        id=f"stock-filter:{job}",
        name=f"Stock filter {job}",
        replace_existing=True,
    )
    return True
