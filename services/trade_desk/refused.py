"""What a trade the AI check refused would have made, worked out after the market closes.

Only its stop loss, its target and the square-off are followed, so a trailing stop or a later
change is not in the figure. A candle that reaches both the stop loss and the target counts as the
stop loss.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from database import trade_setups_db
from services.stock_filter import scan
from services.stock_filter.clock import IST, stored
from services.trade_setups import cost, past_candles
from services.trade_setups.manage import ChargeFor
from services.trade_setups.rules import Candles
from services.trade_setups.settings import minutes_of

Row = Mapping[str, Any]

_MINUTES = 5
#: A signal is acted on seconds after its candle closed, which is when the next one began.
_JUST_BEGUN = 60
#: Days a refusal still waits for a broker that was logged out.
_LOOK_BACK = timedelta(days=7)


def outcome(asked: Row, candles: Candles, square_off: int, charge_for: ChargeFor) -> float | None:
    """The profit after charges in rupees, or None when no candle came after the refusal.

    Args:
        asked: The trade as the rules allowed it.
        candles: The day's candles of what would have been traded.
        square_off: The minute of the day the strategy closes its trades.
        charge_for: The charges of one order, from its side and its value.
    """
    since = asked["at"].replace(tzinfo=IST).timestamp() - _JUST_BEGUN
    sign = 1 if asked["action"] == "BUY" else -1
    stop, target, left = asked["stop"], asked["target"], None
    for index in range(len(candles)):
        if candles.time[index] < since or candles.minute[index] >= square_off:
            continue
        opened = float(candles.open[index])
        worst, best = (candles.low, candles.high)[::sign]
        if stop is not None and (float(worst[index]) - stop) * sign <= 0:
            # A price that opened past the stop loss is sold there, not at the stop loss.
            left = min(opened * sign, stop * sign) * sign
            break
        if target is not None and (float(best[index]) - target) * sign >= 0:
            left = target
            break
        left = float(candles.close[index])
    if left is None:
        return None
    other = "SELL" if asked["action"] == "BUY" else "BUY"
    charges = charge_for(asked["action"], asked["price"] * asked["quantity"])
    charges += charge_for(other, left * asked["quantity"])
    return round((left - asked["price"]) * sign * asked["quantity"] - charges, 2)


def _square_off(user_id: str, kind: str, setup_id: int) -> int | None:
    """When the strategy closes its trades, or None when its refusals cannot be followed."""
    saved = trade_setups_db.get_setup(user_id, setup_id)
    if saved is None or kind == "swing":
        return None
    # Its stop loss and target are then prices of the index, not of the option.
    if saved["config"].get("option", {}).get("judge_by") == "index":
        return None
    return minutes_of(saved["config"]["times"]["square_off"])


def work_out(user_id: str, now: datetime) -> None:
    """Save the result of every refusal that has none yet.

    Raises:
        CandlesUnavailable: When the broker is logged out.
        ScanError: When the trader has no API key.
    """
    waiting = store.refusals_to_follow(user_id, stored(now) - _LOOK_BACK)
    if not waiting:
        return
    runs, api_key = store.runs_of(user_id), scan.api_key_for(user_id)
    for asked in waiting:
        kind, setup_id, _name = runs[asked["run_id"]]
        square_off, net = _square_off(user_id, kind, setup_id), None
        if square_off is not None:
            day = asked["at"].date()
            stock = (asked["exchange"], asked["symbol"], _MINUTES)
            candles = past_candles.load(stock, day, day, api_key)
            if candles is not None:
                net = outcome(asked, candles, square_off, cost.charges(kind))
        store.save_refusal_result(asked["id"], net)


__all__ = ["outcome", "work_out"]
