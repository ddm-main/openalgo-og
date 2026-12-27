"""Keeps each day's option prices, because a broker drops a contract once it expires."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from database import trade_setups_db
from services.stock_filter import scan
from services.trade_desk import contracts
from services.trade_desk.contracts import NoContract
from services.trade_setups import option_days, past_candles
from services.trade_setups.past_candles import CandlesUnavailable
from utils.logging import get_logger

logger = get_logger(__name__)

#: Strikes kept beyond the day's highest and lowest index price, on each side.
_BEYOND = 10
#: The first time a contract is saved, its last week is saved with it.
_DAYS_BACK = 7


def _symbols(option: Mapping[str, Any], now: datetime, api_key: str) -> set[str]:
    """The contracts one setup could have bought today."""
    from services.option_symbol_service import get_available_strikes

    index, today = option["index"], now.date()
    exchange, index_exchange = contracts.INDEXES[index]
    level = past_candles.load((index_exchange, index, 1), today, today, api_key)
    if level is None or not len(level):
        raise CandlesUnavailable(f"Your broker sent no prices for {index} today.")
    try:
        expiry = contracts.choose_expiry(option["expiry"], contracts.expiries(index, today))
    except NoContract as problem:
        logger.warning("No options saved for %s: %s", index, problem)
        return set()
    found = set()
    for kind in ("CE", "PE"):
        strikes = get_available_strikes(index, expiry.strftime("%d%b%y").upper(), kind, exchange)
        if not strikes:
            continue
        first = contracts.nearest(strikes, float(level.low.min())) - _BEYOND
        last = contracts.nearest(strikes, float(level.high.max())) + _BEYOND
        near = strikes[max(0, first) : last + 1]
        found |= {contracts.symbol_of(index, expiry, strike, kind) for strike in near}
    return found


def save_day(user_id: str, now: datetime) -> int:
    """Save today's prices of the options near each index the trader has a setup for.

    Args:
        user_id: The trader.
        now: The time, which must be after the close.

    Returns:
        How many contracts were saved.

    Raises:
        CandlesUnavailable: When the broker is not logged in, or has no prices yet.
    """
    wanted = {
        (each["config"]["option"]["index"], each["config"]["option"]["expiry"])
        for each in trade_setups_db.list_setups(user_id, "option")
    }
    wanted = {each for each in wanted if each[0] in option_days.INDEXES}
    if not wanted:
        return 0
    try:
        api_key = scan.api_key_for(user_id)
    except scan.ScanError as error:
        raise CandlesUnavailable(str(error)) from error
    symbols: set[str] = set()
    for index, expiry in sorted(wanted):
        symbols |= _symbols({"index": index, "expiry": expiry}, now, api_key)
    today = now.date()
    saved = 0
    for symbol in sorted(symbols):
        first = today - timedelta(days=_DAYS_BACK)
        candles = past_candles.load(("NFO", symbol, 1), first, today, api_key)
        saved += candles is not None
    trade_setups_db.drop_old_candles()
    logger.info("Saved today's prices of %d of %d options", saved, len(symbols))
    return saved
