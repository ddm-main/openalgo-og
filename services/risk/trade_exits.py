"""Exits a single trade can use beside its stop, target and trail. Pure, no I/O.

Each function answers one question about a :class:`PositionRisk`; the caller
acts on the answer. A stop these return only ever tightens.
"""

from __future__ import annotations

from services.risk.models import PositionRisk, is_price


def tighter_stop(risk: PositionRisk, candidate: float | None) -> float | None:
    """``candidate`` when it protects more than the stop in force, else that stop."""
    current = risk.effective_stop
    if candidate is None or not is_price(candidate):
        return current
    if current is None:
        return candidate
    return max(current, candidate) if risk.is_long else min(current, candidate)


def best_gain(risk: PositionRisk, last_price: float) -> float:
    """How far the best price seen, this one included, has run in the trade's favour."""
    if not is_price(risk.entry_price) or not is_price(last_price):
        return 0.0
    if risk.is_long:
        return max(risk.highest_price or last_price, last_price) - risk.entry_price
    return risk.entry_price - min(risk.lowest_price or last_price, last_price)


def stop_to_entry(
    risk: PositionRisk, last_price: float, after: float, extra: float
) -> float | None:
    """The stop once the trade has gained ``after``: its entry price and ``extra`` beyond.

    Args:
        risk: The trade as it stands.
        last_price: The price just seen.
        after: The gain that moves the stop, in price terms.
        extra: How far past the entry price, in the trade's favour, to cover charges.

    Returns:
        The stop to use, which is the one in force until the gain is reached.
    """
    if after <= 0 or best_gain(risk, last_price) < after:
        return risk.effective_stop
    level = risk.entry_price + extra if risk.is_long else risk.entry_price - extra
    return tighter_stop(risk, level)


def time_limit_reached(
    risk: PositionRisk, last_price: float, held_minutes: float, limit_minutes: float, gain: float
) -> bool:
    """Whether a trade held for the limit has gained less than ``gain`` in price terms."""
    if held_minutes < limit_minutes or not is_price(last_price):
        return False
    move = last_price - risk.entry_price
    return (move if risk.is_long else -move) < gain


__all__ = ["best_gain", "stop_to_entry", "tighter_stop", "time_limit_reached"]
