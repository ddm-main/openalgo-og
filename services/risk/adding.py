"""Buying more of a trade that is winning, without risking more than it did at first. Pure, no I/O."""

from __future__ import annotations

from dataclasses import replace

from services.risk.models import PositionRisk, is_price


def has_gained(risk: PositionRisk, since: float, last_price: float, distance: float) -> bool:
    """Whether the price has moved ``distance`` in the trade's favour since its last buy.

    A distance of zero or less never counts, because a trade that has not
    gained is never added to.
    """
    if distance <= 0 or not is_price(last_price) or not is_price(since):
        return False
    move = last_price - since if risk.is_long else since - last_price
    # Rounded, so a gain of exactly the distance is not lost to a rounding error.
    return round(move - distance, 6) >= 0


def after_adding(
    risk: PositionRisk,
    held: float,
    price: float,
    quantity: float,
    distance: float,
    most_lost: float,
) -> PositionRisk:
    """The trade once more of it was bought, or sold short.

    Its entry price becomes the average of all of it. Its stop follows the new
    fill by ``distance``, or closer where all of it together would otherwise
    lose more than ``most_lost`` there. It only ever tightens.

    Args:
        risk: The trade before the new fill.
        held: How much of it was open.
        price: What the new part was filled at.
        quantity: How much the new part is.
        distance: How far from its price the first stop was.
        most_lost: The money the whole trade may lose at its stop, before charges.
    """
    total = held + quantity
    average = (risk.entry_price * held + price * quantity) / total
    room = max(0.0, most_lost) / total
    needed = (
        max(price - distance, average - room)
        if risk.is_long
        else min(price + distance, average + room)
    )
    stop, first = risk.effective_stop, risk.initial_stop_price
    if stop is None or (needed > stop if risk.is_long else needed < stop):
        # Also where a stepped trail starts from now on.
        stop = first = needed
    return replace(
        risk, entry_price=average, quantity=total, stop_price=stop, initial_stop_price=first
    )


__all__ = ["after_adding", "has_gained"]
