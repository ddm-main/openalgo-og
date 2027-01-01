"""Watches live prices for a setup that opens a trade as soon as its level is crossed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from services.risk import Side
from services.trade_desk.market import Instrument
from services.trade_desk.opening import Want
from services.trade_desk.signals import Cross, Reading

#: Seconds past its candle a level still counts, while the next candle is being read.
_GRACE = timedelta(seconds=40)
#: How long an order for a crossing may still be taken.
_FRESH = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class _Standing:
    reading: Reading
    until: datetime


#: The levels each setup waits at, by setup and stock. Only the desk's job reads and writes it.
_standing: dict[tuple[int, Instrument], _Standing] = {}


def keep(reading: Reading, *, held: bool) -> None:
    """Replace a stock's levels with those of its newest candle, or drop them while it is held."""
    key = (reading.run_id, reading.instrument)
    _standing.pop(key, None)
    if reading.crosses and not held:
        _standing[key] = _Standing(reading, reading.until + _GRACE)


def waiting(runs: set[int], now: datetime) -> set[Instrument]:
    """The stocks whose price is needed, after forgetting levels that no longer count."""
    for key in [key for key, each in _standing.items() if key[0] not in runs or now > each.until]:
        del _standing[key]
    return {instrument for _run_id, instrument in _standing}


def _is_crossed(cross: Cross, price: float) -> bool:
    return price > cross.level if cross.side is Side.BUY else price < cross.level


def crossed(prices: dict[Instrument, float], now: datetime) -> list[Want]:
    """A trade for every level the price has crossed. Each level is taken once."""
    wants = []
    for key, each in list(_standing.items()):
        price, reading = prices.get(key[1]), each.reading
        cross = next(
            (one for one in reading.crosses if price is not None and _is_crossed(one, price)), None
        )
        if cross is None:
            continue
        del _standing[key]
        wants.append(
            Want(
                reading.run_id,
                reading.instrument,
                cross.side,
                cross.level,
                now + _FRESH,
                reading.levels,
                cross.why,
                reading.strength,
                score=cross.score,
            )
        )
    return wants


__all__ = ["crossed", "keep", "waiting"]
