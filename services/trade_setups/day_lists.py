"""Which stocks the filters would have listed on a past day, and when each would have joined."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import numpy as np

from database import stock_filter_db
from services.stock_filter import nse_daily, scan
from services.stock_filter.filters import (
    AVERAGE_DAYS,
    MIN_HISTORY_DAYS,
    DailyFigures,
    FilterConfig,
    Quote,
    Side,
    day_change_pct,
    days_back,
    passes_daily,
    side_before_volume,
)
from services.trade_setups import simulate
from services.trade_setups.request import day_number
from services.trade_setups.rules import Candles
from services.trade_setups.settings import minutes_of
from utils.trading_calendar import prev_trading_day


@dataclass(frozen=True, slots=True)
class Candidate:
    """A stock that could have passed the filters at some minute of a day."""

    daily: DailyFigures
    previous_close: float


@dataclass(frozen=True, slots=True)
class Join:
    """When a stock was on a day's list, where it comes among those of the same scan, and its side."""

    minute: int
    order: float
    side: Side
    #: The row a list shows for it.
    item: Mapping[str, Any]
    #: When an update took it off because it no longer passed, or None.
    until: int | None = None


def _could_pass(previous_close: float, high: float, low: float, config: FilterConfig) -> bool:
    """Whether any price between a day's low and high would meet the filters that name one."""
    if config.on("price") and (
        high < config.number("price", "min") or low > config.number("price", "max")
    ):
        return False
    up = (high / previous_close - 1) * 100
    down = (1 - low / previous_close) * 100
    least = config.number("day_change", "min_pct") if config.on("day_change") else 0.0
    # Rounded like the filter itself, so an exact 5% is judged the same way.
    return (config.direction != "sell" and round(up, 6) > least) or (
        config.direction != "buy" and round(down, 6) > least
    )


def candidates(
    config: FilterConfig, days: Sequence[date], loaded: dict[date, int]
) -> dict[date, dict[str, Candidate]]:
    """For each day, the stocks worth downloading, with the figures known that morning."""
    fno = scan.listed_symbols("NFO", "name") if config.on("fno_only") else frozenset()
    found = {}
    for day in days:
        before = nse_daily.sessions_back_from(prev_trading_day(day), days_back(config), loaded)
        basis = nse_daily.basis(before[0], before, scan.back_of(config), fno, day)
        ranges = stock_filter_db.ranges_on(day)
        found[day] = {
            row.symbol: Candidate(basis.figures[row.symbol], row.previous_close)
            for row in stock_filter_db.shares_on(day)
            if row.symbol in basis.figures
            and row.symbol in ranges
            and passes_daily(basis.figures[row.symbol], config)
            and _could_pass(row.previous_close, *ranges[row.symbol], config)
        }
    return found


def usual_volume(candles: Candles, before: int, minute: int) -> float | None:
    """The average volume traded by a minute over the 30 days before a day."""
    day = candles.day
    past = np.unique(day[day < before])[-AVERAGE_DAYS:]
    if len(past) < MIN_HISTORY_DAYS:
        return None
    counted = (day >= past[0]) & (day < before) & (candles.minute < minute)
    return float(candles.volume[counted].sum() / len(past))


def quote_at(
    candles: Candles, day: int, minute: int, previous_close: float, scale: float = 1.0
) -> Quote | None:
    """What a scan at a minute would have seen: only candles that had closed by then.

    ``scale`` is how many times the price of that day the candles show it as.
    """
    first, last = np.searchsorted(candles.day, [day, day + 1])
    seen = int(np.searchsorted(candles.minute[first:last] + candles.minutes, minute, side="right"))
    if seen == 0:
        return None
    end = first + seen
    return Quote(
        float(candles.close[end - 1]) / scale,
        previous_close,
        float(candles.open[first]) / scale,
        float(candles.volume[first:end].sum()) * scale,
    )


def joins_at(
    config: FilterConfig, day: date, stock: Candidate, candles: Candles, scale: float = 1.0
) -> Join | None:
    """When a stock would have been on that day's list, or None when no scan would have taken it."""
    number = day_number(day)
    joined: Join | None = None
    first, last = minutes_of(config.scan_time), minutes_of(config.last_entry_time)
    for minute in range(first, last + 1, config.recheck_minutes):
        quote = quote_at(candles, number, minute, stock.previous_close, scale)
        if quote is None:
            continue

        def usual(_symbol: str, at: int = minute) -> float | None:
            volume = usual_volume(candles, number, at)
            return None if volume is None else volume * scale

        if joined is not None:
            if not scan.still_passes(stock.daily, quote, config, joined.side, usual):
                return replace(joined, until=minute)
            continue
        side = side_before_volume(stock.daily, quote, config)
        if side is None:
            continue
        # The usual volume by this time is asked only at the first scan, as the live one does.
        match = scan.match_volume(stock.daily, quote, config, usual if minute == first else None)
        if match is not None:
            item = scan.item_of(stock.daily, quote, side, match)
            joined = Join(minute, -abs(day_change_pct(quote)), side, item)
    return joined


def in_order(joined: Mapping[str, Join]) -> list[simulate.Watched]:
    """A day's list from the first scan to the last, the largest move first in each."""
    ordered = sorted(joined.items(), key=lambda item: (item[1].minute, item[1].order))
    return [
        simulate.Watched(symbol, join.side, join.minute, join.until) for symbol, join in ordered
    ]
