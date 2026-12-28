"""Says in one line why a setup's signal came, for the trader. No I/O."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

import numpy as np

from services.risk import Side
from services.trade_setups import rules
from services.trade_setups.rules import Candles
from services.trade_setups.settings import CANDLE_MINUTES

Values = Mapping[str, Any]

#: Candles the usual volume is taken over.
USUAL_CANDLES = 20
#: From how many times the usual volume it is said.
_BUSY = 1.1


def _side(up: bool, high: str, low: str) -> str:
    return high if up else low


def _average(values: Values, length: str) -> str:
    return f"{values[length]} {values['type'].upper()}"


def _opening_range(v: Values, up: bool) -> str:
    return f"it closed {_side(up, 'above the high', 'below the low')} of the first {v['minutes']} minutes"


#: What each rule says when it starts a trade: its values, and whether it is a buy.
_BEGAN: dict[str, Callable[[Values, bool], str]] = {
    "opening_range": _opening_range,
    "average_cross": lambda v, up: (
        f"the {_average(v, 'fast')} crossed {_side(up, 'above', 'below')} the {_average(v, 'slow')}"
    ),
    "price_average": lambda v, up: (
        f"it crossed {_side(up, 'above', 'below')} its {_average(v, 'length')}"
    ),
    "supertrend": lambda _v, up: f"Supertrend turned {_side(up, 'up', 'down')}",
    "vwap": lambda _v, up: f"it crossed {_side(up, 'above', 'below')} VWAP",
    "rsi": lambda v, up: f"RSI rose above {v['buy']:g}" if up else f"RSI fell below {v['sell']:g}",
    "macd": lambda _v, up: f"MACD crossed {_side(up, 'above', 'below')} its signal line",
    "bollinger": lambda _v, up: (
        f"it closed {_side(up, 'above the upper', 'below the lower')} Bollinger Band"
    ),
    "stochastic": lambda _v, up: (
        f"Stochastic crossed {_side(up, 'above', 'below')} its signal line"
    ),
    "sar": lambda _v, up: f"Parabolic SAR turned {_side(up, 'up', 'down')}",
    "donchian": lambda v, up: (
        f"it closed {_side(up, 'above the highest', 'below the lowest')} price of the last "
        f"{v['length']} candles"
    ),
    "cci": lambda v, up: f"CCI rose above {v['buy']:g}" if up else f"CCI fell below {v['sell']:g}",
    "previous_day": lambda _v, up: (
        f"it closed {_side(up, 'above the high', 'below the low')} of the day before"
    ),
    "pivot_range": lambda _v, up: (
        f"it closed {_side(up, 'above', 'below')} the central pivot range"
    ),
}

#: What a rule with a level says when the price crosses it before a candle closes.
_CROSSED: dict[str, Callable[[Values, bool], str]] = {
    "opening_range": lambda v, up: (
        f"the price crossed {_side(up, 'above the high', 'below the low')} of the first "
        f"{v['minutes']} minutes"
    ),
    "donchian": lambda v, up: (
        f"the price crossed {_side(up, 'above the highest', 'below the lowest')} price of the last "
        f"{v['length']} candles"
    ),
    "previous_day": lambda _v, up: (
        f"the price crossed {_side(up, 'above the high', 'below the low')} of the day before"
    ),
    "pivot_range": lambda _v, up: (
        f"the price crossed {_side(up, 'above', 'below')} the central pivot range"
    ),
}

#: Said when a stock is traded again after its stop loss.
AGAIN = "its entry rules agree again after the stop loss"

#: Said when a stock is traded on a signal that came before it was watched.
LATE = "its entry rules already agreed when it was listed"

#: What each rule says while it agrees with a trade another rule started.
_AGREES: dict[str, Callable[[Values, bool], str]] = {
    "opening_range": lambda v, up: (
        f"price {_side(up, 'above', 'below')} the first {v['minutes']} minutes' range"
    ),
    "average_cross": lambda v, up: (
        f"the {_average(v, 'fast')} {_side(up, 'above', 'below')} the {_average(v, 'slow')}"
    ),
    "price_average": lambda v, up: (
        f"price {_side(up, 'above', 'below')} its {_average(v, 'length')}"
    ),
    "supertrend": lambda _v, up: f"Supertrend {_side(up, 'up', 'down')}",
    "vwap": lambda _v, up: f"price {_side(up, 'above', 'below')} VWAP",
    "rsi": lambda v, up: f"RSI above {v['buy']:g}" if up else f"RSI below {v['sell']:g}",
    "macd": lambda _v, up: f"MACD {_side(up, 'above', 'below')} its signal line",
    "adx": lambda v, _up: f"ADX above {v['above']:g}",
    "bollinger": lambda _v, up: (
        f"price {_side(up, 'above the upper', 'below the lower')} Bollinger Band"
    ),
    "stochastic": lambda _v, up: f"Stochastic {_side(up, 'above', 'below')} its signal line",
    "sar": lambda _v, up: f"Parabolic SAR {_side(up, 'up', 'down')}",
    "donchian": lambda v, up: (
        f"price {_side(up, 'above', 'below')} the range of the last {v['length']} candles"
    ),
    "cci": lambda v, up: f"CCI above {v['buy']:g}" if up else f"CCI below {v['sell']:g}",
    "previous_day": lambda _v, up: (
        f"price {_side(up, 'above', 'below')} the range of the day before"
    ),
    "pivot_range": lambda _v, up: f"price {_side(up, 'above', 'below')} the central pivot range",
    "strong_candle": lambda _v, up: f"a candle closing near its {_side(up, 'high', 'low')}",
    "volume": lambda v, _up: (
        f"volume at least {v['times']:g} times the average of {v['length']} candles"
    ),
}


def needs(rule: Mapping[str, Any]) -> tuple[str, str]:
    """What a rule needs to agree with a buy, and with a sell."""
    words = _AGREES[rule["rule"]]
    return words(rule["values"], True), words(rule["values"], False)


def usual_volume_times(candles: Candles) -> rules.Floats:
    """How many times its usual volume each candle traded, blank where that is not known."""
    times = np.full(len(candles), np.nan)
    if len(candles) <= USUAL_CANDLES:
        return times
    totals = np.concatenate(([0.0], np.cumsum(candles.volume)))
    usual = (totals[USUAL_CANDLES:-1] - totals[: -USUAL_CANDLES - 1]) / USUAL_CANDLES
    volume = candles.volume[USUAL_CANDLES:]
    np.divide(volume, usual, out=times[USUAL_CANDLES:], where=usual > 0)
    return times


def reasons_for(
    entry: Mapping[str, Any],
    base: Candles,
    signals: Iterable[tuple[int, Side]],
    crossed: Collection[int] = (),
) -> dict[int, str]:
    """Why the setup traded at each signal, by the index of the candle it came at.

    Args:
        entry: The setup's entry settings.
        base: The candles the signals were read from; they may be smaller than the setup's own.
        signals: Each signal's candle in ``base``, and its side.
        crossed: The signals whose price crossed a level after that candle, not at its close.
    """
    asked = list(signals)
    if not asked:
        return {}
    size = CANDLE_MINUTES[entry["candle"]]
    candles, finished = base, np.arange(len(base))
    if size != base.minutes:
        candles, finished = rules.larger(base, size)
    votes = [(rule, rules.confirms(rule, candles)) for rule in entry["confirmations"]]
    busy = usual_volume_times(candles)
    trigger = entry["trigger"]
    found = {}
    for index, side in asked:
        at, up = int(finished[index]), side is Side.BUY
        agreed = [
            _AGREES[rule["rule"]](rule["values"], up)
            for rule, sides in votes
            if sides[0 if up else 1][at]
        ]
        # Quiet trading is no reason to trade, so it is not named as one.
        if busy[at] >= _BUSY:
            agreed.append(f"volume {busy[at]:.1f} times usual")
        began = _CROSSED if index in crossed else _BEGAN
        words = began[trigger["rule"]](trigger["values"], up)
        if agreed:
            last = agreed.pop()
            words += f", with {', '.join(agreed)}{' and ' if agreed else ''}{last}"
        found[index] = words
    return found


def why(
    entry: Mapping[str, Any], base: Candles, index: int, side: Side, *, crossed: bool = False
) -> str:
    """Why the setup traded at the close of one candle, or at a level crossed after it."""
    return reasons_for(entry, base, [(index, side)], {index} if crossed else ())[index]


__all__ = ["AGAIN", "LATE", "needs", "reasons_for", "usual_volume_times", "why"]
