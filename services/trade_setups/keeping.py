"""Keeping a winning intraday trade for swing: when, and how it is managed from then on. No I/O.

An intraday trade cannot simply stay overnight: its shares must be bought for
delivery. So the intraday trade closes and the same quantity is bought again as
a trade of its own, with a wider stop loss. That costs one more set of charges.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from services.trade_setups import rules
from services.trade_setups.manage import ExitReason, Trade, Values
from services.trade_setups.rules import Candles
from services.trade_setups.settings import minutes_of

#: The daily Supertrend that says whether a stock is worth holding.
SUPERTREND = (10, 3.0)
#: The minute of the day a kept trade's morning rules are judged, after the opening rush.
MORNING = 9 * 60 + 20

#: Why a kept trade was opened, in the words a trade's reason has.
WHY = "a winning intraday trade is kept for swing, with the daily Supertrend up"


def daily_up(candles: Candles) -> bool | None:
    """Whether a stock's daily Supertrend is up at the last candle, or None when it is not known."""
    if len(candles) < SUPERTREND[0] * 3:
        return None
    return bool(rules.supertrend(candles, *SUPERTREND)[1][-1])


def settings_of(setup: Values) -> Values | None:
    """A setup's settings for keeping trades, or None when it keeps none."""
    keep = setup["exits"].get("keep")
    return keep if keep is not None and keep["on"] else None


def due(setup: Values, minute: float) -> bool:
    """Whether it is time to decide which trades to keep."""
    keep = settings_of(setup)
    return keep is not None and minutes_of(keep["at"]) <= minute < minutes_of(
        setup["times"]["square_off"]
    )


def has_earned(trade: Trade, gross: float, price: float) -> bool:
    """Whether a trade is a buy that has made at least what it first risked.

    ``gross`` is what the parts of it already sold have made.
    """
    if not trade.is_long or trade.buys is None:
        return False
    made = gross + trade.gain_at(price) * trade.quantity
    return round(made - trade.buys.first * trade.buys.distance, 6) >= 0


def quantity_kept(sold: int, price: float, free_money: float) -> int:
    """How many of the shares just sold to buy for delivery: all of them, or what the money covers."""
    return max(0, min(sold, math.floor(free_money / price + 1e-9)))


def kept_setup(setup: Values) -> dict[str, Any]:
    """The settings a kept trade is managed by: its own exits, and no closing time."""
    keep, exits = setup["exits"]["keep"], setup["exits"]
    off = {name: {**exits[name], "on": False} for name in ("partial", "to_entry", "time_limit")}
    return {
        **setup,
        "kept": True,
        "times": {},
        "exits": {
            **exits,
            **off,
            "add": {**exits["add"], "on": False},
            "keep": {**keep, "on": False},
            "opposite": {**exits["opposite"], "on": False},
            "stop": {**exits["stop"], "type": "percent", "value": keep["stop_pct"]},
            "target": {
                **exits["target"],
                "on": keep["target_pct"] > 0,
                "type": "percent",
                "value": keep["target_pct"],
            },
            "trail": {
                **exits["trail"],
                "on": keep["trail_pct"] > 0,
                "type": "smooth",
                "start_pct": keep["trail_after_pct"],
                "distance_pct": keep["trail_pct"],
            },
        },
    }


def is_kept(setup: Mapping[str, Any]) -> bool:
    """Whether a trade's settings are those of one kept for swing."""
    return bool(setup.get("kept"))


def morning_exit(kept: Values, days_held: float, up: bool | None) -> ExitReason | None:
    """Why a kept trade closes this morning whatever its price, or None."""
    if up is False:
        return ExitReason.DAILY_TREND
    most = kept["exits"]["keep"]["days"]
    return ExitReason.TIME_LIMIT if most and days_held >= most else None


__all__ = [
    "MORNING",
    "WHY",
    "daily_up",
    "due",
    "is_kept",
    "has_earned",
    "kept_setup",
    "morning_exit",
    "quantity_kept",
    "settings_of",
]
