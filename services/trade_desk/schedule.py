"""The clocks of the running setups, on the strategy scheduler."""

from __future__ import annotations

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from database import trade_desk_db as store
from services.stock_filter.clock import IST, now_ist, stored
from services.trade_desk import desk, review, settings, signals
from services.trade_setups.settings import minutes_of
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

REVIEW_AT = "09:20"
#: A computer that wakes up late still gets its review until then.
_REVIEW_UNTIL = "11:00"


def review_tick() -> None:
    """Once each trading morning, for every trader who has it on."""
    now = now_ist()
    minute = now.hour * 60 + now.minute
    if not is_trading_day(now.date()):
        return
    if not minutes_of(REVIEW_AT) <= minute < minutes_of(_REVIEW_UNTIL):
        return
    try:
        for user_id in store.reviewed_users():
            last = store.get_review(user_id)
            done = last is not None and last["at"].date() == stored(now).date()
            if not done and settings.load(user_id)["review_on"]:
                run_review(user_id)
    finally:
        remove_all_scoped_sessions()


def run_review(user_id: str) -> None:
    try:
        review.run_review(user_id, now_ist())
    except Exception:
        logger.exception("The morning review failed")
        store.add_event(
            user_id,
            None,
            "problem",
            "The morning review could not be made. Check that your broker is logged in.",
            stored(now_ist()),
        )
        store.save_review(user_id, stored(now_ist()), {"rows": [], "unread": ["sandbox", "live"]})
    finally:
        remove_all_scoped_sessions()


def start() -> None:
    from services.strategy_module import scheduler

    jobs = scheduler.start()
    jobs.add_job(
        desk.tick,
        IntervalTrigger(seconds=desk.EVERY, timezone=IST),
        id="trade-desk:tick",
        name="Running setups",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    jobs.add_job(
        signals.tick,
        CronTrigger(second="4,19,34,49", timezone=IST),
        id="trade-desk:signals",
        name="Running setups' signals",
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
