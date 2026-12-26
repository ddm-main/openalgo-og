"""The P&L of one position through a day, from its fills and its minute prices.

At any moment the P&L is the money its fills brought in plus what the open
quantity is worth, so a partial exit, a re-entry and an exit that turns the
position round need no rule of their own. Nothing here does I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

import pandas as pd


class Fill(NamedTuple):
    """One trade: its time (None when the broker sent none), signed quantity and price."""

    at: datetime | None
    quantity: float
    price: float


class Carried(NamedTuple):
    """What was open before the day's first fill, and what it cost per unit."""

    quantity: float
    price: float


NOTHING_CARRIED = Carried(0.0, 0.0)


def carried_in(fills: Sequence[Fill], open_quantity: float, average_price: float) -> Carried:
    """What today's fills started from, worked back from the position still open.

    A closed position answers nothing carried, because its average price no
    longer says what it cost.
    """
    before = open_quantity - sum(fill.quantity for fill in fills)
    if open_quantity == 0 or before == 0:
        return NOTHING_CARRIED
    if all(fill.quantity * open_quantity > 0 for fill in fills):
        # Only adds: the broker's average already mixes them in, so take them out.
        cost = open_quantity * average_price - sum(fill.quantity * fill.price for fill in fills)
        return Carried(before, cost / before)
    return Carried(before, average_price)


def pnl_curve(
    prices: pd.Series, fills: Sequence[Fill], carried: Carried = NOTHING_CARRIED
) -> pd.Series:
    """The P&L at each price.

    A fill counts from the first candle at or after it. One later than the last
    candle counts in the last candle, or its result would be missing from the
    total, and one with no time counts from the start for the same reason.

    Args:
        prices: Minute closes, indexed by time and in order.
        fills: The day's fills, in any order.
        carried: What was open before them.
    """
    quantity = pd.Series(float(carried.quantity), index=prices.index)
    cash = pd.Series(-float(carried.quantity) * carried.price, index=prices.index)
    if prices.empty:
        return cash
    for fill in fills:
        first = 0 if fill.at is None else int(prices.index.searchsorted(fill.at))
        first = min(first, len(prices) - 1)
        quantity.iloc[first:] += fill.quantity
        cash.iloc[first:] -= fill.quantity * fill.price
    return cash + quantity * prices
