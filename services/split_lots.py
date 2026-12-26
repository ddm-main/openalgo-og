"""Whole-lot check for an order that is sent in parts.

A futures or options order trades in whole lots, so a split size that is not a
multiple of the lot size makes orders the exchange rejects. The split services
ask here before they send anything.
"""

from database.token_db import get_symbol_info
from utils.constants import FNO_EXCHANGES


def whole_lot_refusal(symbol: str, exchange: str, quantity: int, split_size: int) -> str | None:
    """Why an order must not be split this way, in a trader's words.

    Args:
        symbol: The OpenAlgo symbol being traded.
        exchange: The exchange it trades on.
        quantity: The whole order's quantity in units.
        split_size: The most units one of its parts may carry.

    Returns:
        The reason, or None when every part is a whole number of lots or the
        symbol does not trade in lots.
    """
    if exchange not in FNO_EXCHANGES:
        return None
    info = get_symbol_info(symbol, exchange)
    lot_size = int(info.lotsize) if info is not None and info.lotsize else 0
    if lot_size <= 0:
        return (
            f"The lot size of {symbol} is not known, so the order was not split or sent. "
            "Download the master contract again, then retry."
        )
    if quantity % lot_size:
        return (
            f"{symbol} trades in lots of {lot_size}, and {quantity} is not a whole number of lots."
        )
    # A split size at or above the quantity sends one order, whatever its size.
    if split_size < quantity and split_size % lot_size:
        whole = split_size // lot_size * lot_size
        example = whole or lot_size
        return (
            f"{symbol} trades in lots of {lot_size}, so a split size of {split_size} would send "
            f"part of a lot. Use a multiple of {lot_size}, such as {example}."
        )
    return None
