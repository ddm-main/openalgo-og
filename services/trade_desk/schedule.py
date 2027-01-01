"""The clocks of the running setups, on the strategy scheduler."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from database import trade_desk_db as store
from database import trade_setups_db
from services.stock_filter.clock import IST, now_ist, stored
from services.stock_filter.scan import ScanError
from services.trade_desk import (
    day_message,
    desk,
    readiness,
    refused,
    review,
    settings,
    signals,
    studies,
)
from services.trade_setups import option_saving
from services.trade_setups.past_candles import CandlesUnavailable
from services.trade_setups.settings import minutes_of
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

REVIEW_AT = "09:20"
#: A computer that wakes up late, or a late broker login, still gets its review until the close.
_REVIEW_UNTIL = "15:30"
#: Until then, a review that could not read every position is made again this often, because the
#: day's broker login often comes after it.
_LOOK_AGAIN_AFTER = timedelta(minutes=5)
SAVE_OPTIONS_AT = "16:15"
DAY_MESSAGE_AT = "15:35"
PREPARE_AT = "16:05"
#: The last day saved for each trader. Losing it in a restart costs one quick look.
_options_saved: dict[str, date] = {}
#: The last day whose results were got ready for each trader. Kept and lost in the same way.
_prepared: dict[str, date] = {}


def review_tick() -> None:
    """Each trading morning, for every trader who has it on, until every position was read."""
    now = now_ist()
    minute = now.hour * 60 + now.minute
    if not is_trading_day(now.date()):
        return
    if not minutes_of(REVIEW_AT) <= minute < minutes_of(_REVIEW_UNTIL):
        return
    try:
        for user_id in store.reviewed_users():
            if _review_is_due(user_id, stored(now)) and settings.load(user_id)["review_on"]:
                run_review(user_id)
    finally:
        remove_all_scoped_sessions()


def _review_is_due(user_id: str, at: datetime) -> bool:
    last = store.get_review(user_id)
    if last is None or last["at"].date() != at.date():
        return True
    return bool(last["result"]["unread"]) and at - last["at"] >= _LOOK_AGAIN_AFTER


def run_review(user_id: str) -> None:
    before = store.get_review(user_id)
    try:
        review.run_review(user_id, now_ist())
    except Exception:
        logger.exception("The morning review failed")
        at, unread = stored(now_ist()), ["sandbox", "live"]
        told = before is not None and before["at"].date() == at.date()
        if not told or before["result"]["unread"] != unread:
            store.add_event(
                user_id,
                None,
                "problem",
                "The morning review could not be made. Check that your broker is logged in.",
                at,
            )
        store.save_review(user_id, at, {"rows": [], "unread": unread})
    finally:
        remove_all_scoped_sessions()


def login_reminder_tick() -> None:
    """Each trading morning from 9:00, ask whoever has a strategy on to log in to the broker."""
    now = now_ist()
    minute = now.hour * 60 + now.minute
    if not is_trading_day(now.date()):
        return
    if not readiness.REMIND_FROM <= minute < signals.MARKET_CLOSE:
        return
    try:
        for user_id in store.users_with_runs():
            try:
                readiness.remind(user_id, now)
            except Exception:
                logger.exception("The broker login reminder could not be sent")
    finally:
        remove_all_scoped_sessions()


def day_message_tick() -> None:
    """After the market closes, send each trader what the day made. A late computer sends it late."""
    now = now_ist()
    if not is_trading_day(now.date()) or now.hour * 60 + now.minute < minutes_of(DAY_MESSAGE_AT):
        return
    try:
        for user_id in day_message.waiting(now):
            try:
                day_message.send(user_id, now)
            except Exception:
                logger.exception("The day's result could not be sent")
    finally:
        remove_all_scoped_sessions()


def save_options_tick() -> None:
    """Each trading evening, keep the option prices a broker drops once they expire.

    A computer that was off, or a broker that was logged out, is tried again
    every quarter of an hour until midnight.
    """
    now = now_ist()
    if not is_trading_day(now.date()) or now.hour * 60 + now.minute < minutes_of(SAVE_OPTIONS_AT):
        return
    try:
        for user_id in trade_setups_db.users_with("option"):
            if settings.load(user_id)["save_options"]:
                _save_options(user_id, now)
    finally:
        remove_all_scoped_sessions()


def _save_options(user_id: str, now: datetime) -> None:
    if _options_saved.get(user_id) == now.date():
        return
    try:
        option_saving.save_day(user_id, now)
    except CandlesUnavailable:
        logger.info("Today's option prices wait for the broker login")
        return
    except Exception:
        logger.exception("Today's option prices could not be saved")
        return
    _options_saved[user_id] = now.date()


def prepare_results_tick() -> None:
    """Each trading evening, look at the running strategies' day once, so that its prices are saved.

    The first look at a strategy's results would otherwise wait while the broker is asked for every
    stock of the day. A broker that was logged out is tried again every quarter of an hour.
    """
    now = now_ist()
    if not is_trading_day(now.date()) or now.hour * 60 + now.minute < minutes_of(PREPARE_AT):
        return
    try:
        for user_id in store.users_with_runs():
            _prepare_results(user_id, now)
    finally:
        remove_all_scoped_sessions()


def _prepare_results(user_id: str, now: datetime) -> None:
    if _prepared.get(user_id) == now.date():
        return
    try:
        for setup_id in {run["setup_id"] for run in store.list_runs(user_id)}:
            studies.study(user_id, setup_id, "sandbox", now.date(), now)
        refused.work_out(user_id, now)
    except (CandlesUnavailable, ScanError):
        logger.info("The day's results wait for the broker login")
        return
    except Exception:
        logger.exception("The day's results could not be got ready")
        return
    _prepared[user_id] = now.date()


def start() -> None:
    from services.strategy_module import scheduler

    jobs = scheduler.start()
    jobs.add_job(
        desk.tick,
        IntervalTrigger(seconds=desk.EVERY, timezone=IST),
        id="trade-desk:tick",
        name="Running strategies",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        signals.tick,
        CronTrigger(second="4,19,34,49", timezone=IST),
        id="trade-desk:signals",
        name="Running strategies' signals",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        review_tick,
        CronTrigger(second=8, timezone=IST),
        id="trade-desk:review",
        name="Morning review",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        login_reminder_tick,
        CronTrigger(hour="9-15", second=20, timezone=IST),
        id="trade-desk:login-reminder",
        name="Broker login reminder",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        day_message_tick,
        CronTrigger(hour="15-23", second=40, timezone=IST),
        id="trade-desk:day-message",
        name="The day's result",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        save_options_tick,
        CronTrigger(hour="16-23", minute="*/15", second=30, timezone=IST),
        id="trade-desk:save-options",
        name="Saving option prices",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        prepare_results_tick,
        CronTrigger(hour="16-23", minute="5-59/15", second=30, timezone=IST),
        id="trade-desk:prepare-results",
        name="Getting the day's results ready",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


def review_now(user_id: str) -> None:
    """Hand a review to the scheduler's threads, so the request does not wait for it."""
    from services.strategy_module import scheduler

    scheduler.start().add_job(
        run_review,
        args=(user_id,),
        id="trade-desk:review-now",
        name="Review asked for",
        replace_existing=True,
    )
