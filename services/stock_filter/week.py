"""How far shares moved over the last seven days, for reference beside a day's list."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta

from database import stock_filter_db as store

DAYS = 7
#: How much further back the close may be, over a weekend and holidays, before it is not a week.
_FURTHER = 7


def changes(day: date, prices: Mapping[str, float]) -> dict[str, float]:
    """The change in percent of each price since the last close seven or more days before.

    A share with no close then is left out, and so is one with a split, bonus or similar since,
    because its two prices do not compare.
    """
    newest = day - timedelta(days=DAYS)
    held = [on for on, shares in store.loaded_dates().items() if shares > 0 and on <= newest]
    if not prices or not held or (since := max(held)) < newest - timedelta(days=_FURTHER):
        return {}
    split = store.price_changes_between(since, day)
    return {
        symbol: round((prices[symbol] / close - 1) * 100, 2)
        for symbol, close in store.closes_on(since, prices).items()
        if close > 0 and symbol not in split
    }
