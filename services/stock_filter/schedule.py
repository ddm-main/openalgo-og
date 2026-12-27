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
from services.stock_filter import delivery, nse_daily, price_bands, scan
from services.stock_filter.clock import IST, now_ist, stored
from services.stock_filter.filters import FilterConfig, FilterConfigError
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

Job = Literal["load", "scan", "recheck"]

TICK_JOB_ID = "stock-filter:tick"
RETRY_SCAN_AFTER = timedelta(minutes=5)
RETRY_LOAD_AFTER = timedelta(minutes=30)

#: When NSE's file was last asked for and what went wrong, for the retry gap
#: and the page. Written only by the job that holds the slot in ``scan.claim``.
_last_load: tuple[datetime, str | None] | None = None


def _at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, clock_time.fromisoformat(hhmm))


def scan_due(config: FilterConfig, today: dict[str, Any] | None, now: datetime) -> Job | None:
    """The scan step due now, if any. ``now`` and the list's times are IST wall times."""
    if not _at(now.date(), config.scan_time) <= now <= _at(now.date(), config.last_entry_time):
        return None
    if today is None:
        return "scan"
    if today["problem"] is not None and now - today["attempted_at"] < RETRY_SCAN_AFTER:
        return None
    if today["scanned_at"] is None:
        return "scan"
    due = now - today["checked_at"] >= timedelta(minutes=config.recheck_minutes)
    return "recheck" if due else None


def _load_due(now: datetime) -> bool:
    if _last_load is not None and now - _last_load[0] < RETRY_LOAD_AFTER:
        return False
    if price_bands.is_old(now):
        return True
    loaded = store.loaded_dates()
    return nse_daily.missing_dates(nse_daily.newest_expected(now), loaded) or bool(
        delivery.missing(delivery.newest_days(loaded))
    )


def load_problem() -> str | None:
    return None if _last_load is None else _last_load[1]


def _load() -> None:
    global _last_load
    problem: str | None = None
    try:
        nse_daily.load_missing(now_ist())
        delivery.load(delivery.newest_days(store.loaded_dates()))
        price_bands.current()
    except nse_daily.NseDataError as error:
        problem = str(error)
    except Exception:
        logger.exception("Loading NSE's daily files failed")
        problem = "NSE's figures could not be saved. The details are in OpenAlgo's error log."
    _last_load = (now_ist(), problem)


def run_job(job: Job, user_id: str) -> None:
    """Run one step now, unless another is running. Used by the clock and by the page's buttons."""
    try:
        with scan.claim(job) as won:
            if not won:
                return
            if job == "load":
                _load()
            else:
                scan.run_scan(user_id, first=job == "scan")
    except Exception:
        logger.exception("Stock filter step %s failed", job)
    finally:
        remove_all_scoped_sessions()


def tick() -> None:
    """The recurring job: one step for each trader who turned the daily scan on."""
    try:
        users = store.users_with_daily_scan()
        now = now_ist()
        for user_id in users:
            if _load_due(now):
                run_job("load", user_id)
            if not is_trading_day(now.date()):
                continue
            try:
                config, _enabled = scan.settings_for(user_id)
            except FilterConfigError:
                logger.exception("Stored stock filters cannot be read; the daily scan is skipped")
                continue
            job = scan_due(config, store.get_list(user_id, now.date()), stored(now))
            if job is not None:
                run_job(job, user_id)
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


def start_now(job: Job, user_id: str) -> bool:
    """Hand a step to the scheduler's threads, so the request does not wait for it.

    Returns:
        False when a step is already running.
    """
    from services.strategy_module import scheduler

    if scan.running_job() is not None:
        return False
    scheduler.start().add_job(
        run_job,
        args=(job, user_id),
        id=f"stock-filter:{job}",
        name=f"Stock filter {job}",
        replace_existing=True,
    )
    return True
