"""Whether the day so far keeps a setup out of a signal. No I/O."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from services.risk import Side

#: The bands NSE uses, narrowest first.
_STEPS = (2.0, 5.0, 10.0, 20.0)

#: A share's daily price limit in percent, infinity for one without, None when it is not known.
Band = float | None


@dataclass(frozen=True, slots=True)
class Today:
    """What a signal is held against: the last day's close, NIFTY, its price limit and its score."""

    last_close: float
    nifty_up: bool | None = None
    band: Band = None
    #: The signal's score as a buy and as a sell, blank when it could not be worked out.
    scores: tuple[float, float] = (math.nan, math.nan)


def is_clear(price: float, last_close: float, band: float, within_pct: float) -> bool:
    """Whether a price is more than ``within_pct`` percent from the day's highest and lowest allowed.

    A price outside the band means it was wider that day, which a past test can
    meet because only today's bands are known; the next wider one is then used.
    """
    if math.isinf(band):
        return True
    moved = abs(price / last_close - 1) * 100
    if math.isnan(moved):
        return False
    allowed = next((step for step in (band, *_STEPS) if step >= band and moved <= step + 0.1), None)
    if allowed is None:
        return True
    top, bottom = last_close * (1 + allowed / 100), last_close * (1 - allowed / 100)
    left = min(top - price, price - bottom) / price * 100
    return round(left, 6) > within_pct


def refused_by_day(entry: Mapping[str, Any], side: Side, price: float, today: Today) -> str | None:
    """Why the day so far keeps a setup out of a signal, or None. An unknown value refuses."""
    last_close, nifty = today.last_close, today.nifty_up
    within = entry.get("near_limit_pct")
    if within:
        if today.band is None:
            return "limit_unknown"
        # Written this way round, so a last close that is not known refuses too.
        if not is_clear(price, last_close, today.band, within):
            return "near_limit"
    if entry["most_run_pct"]:
        move = round(abs(price / last_close - 1) * 100, 6)
        if not move <= entry["most_run_pct"]:
            return "moved_too_far"
    if entry.get("with_nifty") and (nifty is None or nifty != (side is Side.BUY)):
        return "against_nifty"
    least = entry.get("least_score")
    # Written this way round, so a score that is not known refuses too.
    if least and not today.scores[0 if side is Side.BUY else 1] >= least:
        return "low_score"
    return None
