"""Compares a broker's past prices of one day with NSE's own daily file. No I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from services.trade_setups.rules import Candles

if TYPE_CHECKING:
    from services.trade_setups.option_days import Listed

#: How far a day's high or low may be from NSE's, in percent.
_RANGE_PCT = 0.5
#: NSE's closing price is worked out from the end of the day, so it is not the last trade.
_CLOSE_PCT = 1.5
#: How far a day's volume may be from NSE's, in percent.
_VOLUME_PCT = 10.0
#: An option trading this many rupees a day trades every minute. A share does not: with its
#: price at the day's limit, or its trading in a few bursts, many minutes pass without a trade.
_BUSY_VALUE = 100_000_000
_MOST_MISSING_MINUTES = 5
#: How far an option's high, low or last price may be from NSE's: the larger of the two. A broker's
#: candles can miss a spike of one trade; Kotak's were 2.8% off at one low on 24 December 2026. A
#: wrong contract or scale is off by far more.
_OPTION_PCT = 5.0
_OPTION_RUPEES = 0.25


@dataclass(frozen=True, slots=True)
class NseDay:
    """One share's day in NSE's file."""

    high: float
    low: float
    close: float
    volume: float
    traded_value: float


@dataclass(frozen=True, slots=True)
class Problem:
    """Why a share is left out of a test on one day, with both figures."""

    #: prices, high, low, close, minutes or volume.
    what: str
    broker: float | None
    nse: float | None

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.what, "broker": self.broker, "nse": self.nse}


def _off(broker: float, nse: float) -> float:
    return abs(broker / nse - 1) * 100 if nse else float(broker != nse) * 100


def session_minutes(times: np.ndarray[Any, np.dtype[np.int64]]) -> int:
    """How many minutes a day's session had, from the candle times of every share that day."""
    return int(times.max() - times.min()) // 60 + 1 if len(times) else 0


def check_day(day: Candles, nse: NseDay, session: int, needs_volume: bool) -> Problem | None:
    """Why one share's candles for one day cannot be trusted, or None when they can.

    Args:
        day: The broker's candles of that day only.
        nse: The same day in NSE's file.
        session: Minutes in that day's session.
        needs_volume: Whether the setup decides by volume.
    """
    if not len(day):
        return Problem("prices", None, nse.close)
    for name, broker, truth, most in (
        ("high", float(day.high.max()), nse.high, _RANGE_PCT),
        ("low", float(day.low.min()), nse.low, _RANGE_PCT),
        ("close", float(day.close[-1]), nse.close, _CLOSE_PCT),
    ):
        if _off(broker, truth) > most:
            return Problem(name, round(broker, 2), round(truth, 2))
    differs = volume_off(day, nse)
    missing = session - len(day)
    # A minute without a trade has no candle. It is missing only when its volume is missing too.
    if (
        differs
        and day.minutes == 1
        and nse.traded_value >= _BUSY_VALUE
        and missing > _MOST_MISSING_MINUTES
    ):
        return Problem("minutes", len(day), session)
    if needs_volume and differs:
        return Problem("volume", float(day.volume.sum()), nse.volume)
    return None


def check_option(day: Candles, truth: Listed, session: int) -> Problem | None:
    """Why one option's candles for one day cannot be trusted, or None when they can.

    An option of a few rupees moves several percent in one step of its price, so
    a small difference in rupees is let through.
    """
    if not len(day):
        return Problem("prices", None, truth.last)
    for name, broker, nse in (
        ("high", float(day.high.max()), truth.high),
        ("low", float(day.low.min()), truth.low),
        ("close", float(day.close[-1]), truth.last),
    ):
        if abs(broker - nse) > max(_OPTION_RUPEES, nse * _OPTION_PCT / 100):
            return Problem(name, round(broker, 2), round(nse, 2))
    traded = truth.volume * truth.lot * truth.last
    # Options trade on after the index has closed, and a session is counted from the index.
    found = int((day.time < day.time[0] + session * 60).sum())
    if traded >= _BUSY_VALUE and session - found > _MOST_MISSING_MINUTES:
        return Problem("minutes", found, session)
    return None


def volume_off(day: Candles, nse: NseDay) -> bool:
    """Whether the day's volume is far from NSE's."""
    return _off(float(day.volume.sum()), nse.volume) > _VOLUME_PCT


__all__ = ["NseDay", "Problem", "check_day", "check_option", "session_minutes", "volume_off"]
