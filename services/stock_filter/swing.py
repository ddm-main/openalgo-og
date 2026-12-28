"""The day's list of stocks to keep for days, from NSE's closing figures of the day before.

Making it needs no live price, so the list of any loaded day can be worked out
again, and a past test sees what the list held that morning. While the market is
open ``check`` holds it to today's prices, which a past test does not do.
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
    day_change_pct,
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


def strongest(config: FilterConfig, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The first of a list that is in order of strength, as many as the filters keep."""
    return items[: int(config.number("strongest", "most"))] if config.on("strongest") else items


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
    known = [item for item in found if item["symbol"] in listed]
    counts = (checked, len(found) - len(known))
    items = strongest(config, known)
    traded = scan.traded_on(user_id, today)
    store.save_list(user_id, today, items, counts, stored(now_ist()), "swing", keep=traded)
    logger.info("Swing list: %d stock(s)", len(items))


def check(user_id: str) -> None:
    """Hold today's list to today's prices: a stock that falls too far is off it until it recovers.

    So is one the intraday list has for a sell, because one stock cannot be both.
    Stocks with a trade today, and those the trader took off or put back, stay as
    they are. The outcome, good or bad, is stored on the list for the page to show.
    """
    now = now_ist()
    today = now.date()
    found = store.get_list(user_id, today, "swing")
    if found is None or found["scanned_at"] is None:
        return
    try:
        config, _enabled = scan.settings_for(user_id, "swing")
        quotes = scan.live_quotes(
            [row["symbol"] for row in found["stocks"]], scan.api_key_for(user_id)
        )
        if found["stocks"] and not quotes:
            raise scan.ScanError(
                "Your broker sent no price for the swing stocks, so they could not be checked. "
                "OpenAlgo tries again by itself."
            )
        most = config.number("falling_today", "max_pct") if config.on("falling_today") else None
        sells = _sold_today(user_id, today)
        falling = {
            symbol
            for symbol, quote in quotes.items()
            if symbol in sells or (most is not None and day_change_pct(quote) < -most)
        }
        moves = {
            symbol: (quote.price, round(day_change_pct(quote), 2))
            for symbol, quote in quotes.items()
        }
        store.check_swing_list(
            user_id, today, falling, moves, scan.traded_on(user_id, today), stored(now_ist())
        )
    except (scan.ScanError, FilterConfigError) as error:
        store.record_failure(user_id, today, str(error), stored(now_ist()), "swing")
    except Exception:
        logger.exception("The swing list could not be checked")
        store.record_failure(user_id, today, scan.FAULT, stored(now_ist()), "swing")


def _sold_today(user_id: str, today: date) -> set[str]:
    """The stocks on today's intraday list for a sell."""
    found = store.get_list(user_id, today)
    rows = [] if found is None else found["stocks"]
    return {row["symbol"] for row in rows if row["side"] == "sell" and not row["removed"]}


def try_on_last_day(config: FilterConfig, now: datetime) -> dict[str, Any]:
    """What the filters list from NSE's newest loaded day.

    Raises:
        NseDataError: When NSE's figures are not loaded.
        ScanError: When a filter's own figures are not here.
    """
    loaded = store.loaded_dates()
    newest = scan.newest_loaded(loaded, now)
    found, checked = at_close(config, newest, loaded)
    items = strongest(config, found)
    return {"trade_date": newest.isoformat(), "checked": checked, "stocks": items}
