"""Finds how a broker shows prices from before a split or a bonus. No I/O.

After a one for two split many brokers halve every older price, so that charts
stay smooth. NSE's file of an older day keeps the price that was paid then.
"""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from services.trade_setups.data_check import NseDay
from services.trade_setups.rules import Candles

#: Splits and bonuses are whole numbers of shares for whole numbers of shares, none larger than this.
_LARGEST = 20
#: How far each price may be from the scale found, as a share of it.
_MOST_OFF = 0.005
#: Closer to 1 than this is a dividend or a small error, not a split.
_LEAST_CHANGE = 0.03


def scale_of(day: Candles, nse: NseDay) -> float:
    """How many times NSE's price of a day the broker's candles show, or 1 when they do not differ so.

    The high and the low must both agree with one simple fraction, so that wrong
    prices are not taken for a split. Ask only about a stock that had one since.
    """
    if not len(day):
        return 1.0
    high, low = float(day.high.max()) / nse.high, float(day.low.min()) / nse.low
    simple = Fraction((high + low) / 2).limit_denominator(_LARGEST)
    if simple <= 0 or simple.numerator > _LARGEST or abs(simple - 1) < _LEAST_CHANGE:
        return 1.0
    scale = float(simple)
    if any(abs(seen / scale - 1) > _MOST_OFF for seen in (high, low)):
        return 1.0
    return scale


def rescaled(nse: NseDay, scale: float) -> NseDay:
    """NSE's figures on the broker's scale. The money traded is the same on both."""
    if scale == 1:
        return nse
    return replace(
        nse,
        high=nse.high * scale,
        low=nse.low * scale,
        close=nse.close * scale,
        volume=nse.volume / scale,
    )


__all__ = ["rescaled", "scale_of"]
