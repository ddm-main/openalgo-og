"""The day's list of stocks to keep for days, from NSE's closing figures of the day before.

Nothing here needs a live price, so the list of any loaded day can be worked
out again, and a past test sees what the list held that morning.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from database import stock_filter_db as store
from services.stock_filter import delivery, nse_daily, scan
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.filters import (
    FilterConfig,
    FilterConfigError,
    days_back,
    swing_side,
    trend_pct,
)
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, next_trading_day, prev_trading_day

logger = get_logger(__name__)


def at_close(
    config: FilterConfig, closed: date, loaded: dict[date, int]
) -> tuple[list[dict[str, Any]], int]:
    """The stocks that pass at a day's close, the strongest trend first, and how many were checked.

    Args:
        config: The swing filters.
        closed: The day whose closing figures are judged, or a later day without a session.
        loaded: The loaded dates.

    Raises:
        NseDataError: When a day the filters look at is not loaded.
        ScanError: When a filter's own figures are not here.
    """
    sessions = nse_daily.sessions_back_from(closed, days_back(config) + 1, loaded)
    scan.need_extras(config, sessions[:1])
    items = []
    # Bought on the next day at the earliest, so a split or a bonus that day leaves a stock out.
    judged = scan.judge_closed_day(config, sessions, next_trading_day(sessions[0]), sessions[0])
    for daily, quote in judged:
        side = swing_side(daily, quote, config)
        match = scan.match_volume(daily, quote, config, None) if side is not None else None
        if side is None or match is None:
            continue
        moved = trend_pct(daily, quote) if config.on("trend") else None
        row = scan.item_of(daily, quote, side, match)
        items.append({**row, "trend_pct": None if moved is None else round(moved, 2)})
    items.sort(key=_strength, reverse=True)
    return items, len(judged)


def _strength(item: dict[str, Any]) -> float:
    trend = item["trend_pct"]
    return float(item["change_pct"] if trend is None else trend)


def for_day(
    config: FilterConfig, day: date, loaded: dict[date, int]
) -> tuple[list[dict[str, Any]], int]:
    """A day's list as it stood that morning, and how many stocks were checked."""
    return at_close(config, prev_trading_day(day), loaded)


def load_for(config: FilterConfig, days: Iterable[date], back: int) -> dict[date, int]:
    """Load NSE's figures for the lists of some past days. Returns the dates that are loaded.

    Args:
        config: The swing filters.
        days: The days whose closing figures will be judged.
        back: How many trading days ago the first of them is.
    """
    nse_daily.load_missing(now_ist(), back + days_back(config) + 1)
    loaded = store.loaded_dates()
    if config.on("delivery"):
        delivery.load(day for day in days if loaded.get(day, 0) > 0)
    return loaded


def make(user_id: str) -> None:
    """Make today's list. The outcome, good or bad, is stored on it for the page to show."""
    today = now_ist().date()
    try:
        if not is_trading_day(today):
            raise scan.ScanError(
                "The market is closed today. Use Try on the last trading day instead."
            )
        config, _enabled = scan.settings_for(user_id, "swing")
        listed = scan.broker_stocks()
        found, checked = for_day(config, today, store.loaded_dates())
    except (scan.ScanError, FilterConfigError, nse_daily.NseDataError) as error:
        store.record_failure(user_id, today, str(error), stored(now_ist()), "swing")
        return
    except Exception:
        logger.exception("The swing list could not be made")
        store.record_failure(user_id, today, scan.FAULT, stored(now_ist()), "swing")
        return
    items = [item for item in found if item["symbol"] in listed]
    counts = (checked, len(found) - len(items))
    store.save_list(user_id, today, items, counts, stored(now_ist()), "swing")
    logger.info("Swing list: %d stock(s)", len(items))


def try_on_last_day(config: FilterConfig, now: datetime) -> dict[str, Any]:
    """What the filters list from NSE's newest loaded day.

    Raises:
        NseDataError: When NSE's figures are not loaded.
        ScanError: When a filter's own figures are not here.
    """
    loaded = store.loaded_dates()
    newest = scan.newest_loaded(loaded, now)
    items, checked = at_close(config, newest, loaded)
    return {"trade_date": newest.isoformat(), "checked": checked, "stocks": items}
