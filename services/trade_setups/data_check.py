"""Compares a broker's past prices of one day with NSE's own daily file. No I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from services.trade_setups.rules import Candles

#: How far a day's high or low may be from NSE's, in percent.
_RANGE_PCT = 0.5
#: NSE's closing price is worked out from the end of the day, so it is not the last trade.
_CLOSE_PCT = 1.5
#: How far a day's volume may be from NSE's, in percent.
_VOLUME_PCT = 10.0
#: A share trading this many rupees a day trades every minute.
_BUSY_VALUE = 100_000_000
_MOST_MISSING_MINUTES = 5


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
    missing = session - len(day)
    if day.minutes == 1 and nse.traded_value >= _BUSY_VALUE and missing > _MOST_MISSING_MINUTES:
        return Problem("minutes", len(day), session)
    if needs_volume and volume_off(day, nse):
        return Problem("volume", float(day.volume.sum()), nse.volume)
    return None


def volume_off(day: Candles, nse: NseDay) -> bool:
    """Whether the day's volume is far from NSE's."""
    return _off(float(day.volume.sum()), nse.volume) > _VOLUME_PCT


__all__ = ["NseDay", "Problem", "check_day", "session_minutes", "volume_off"]
