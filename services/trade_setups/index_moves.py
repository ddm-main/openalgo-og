"""How the indexes an option setup follows moved on a day."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from services.stock_filter import scan
from services.stock_filter.clock import stored
from services.trade_desk import market
from services.trade_desk.contracts import INDEXES
from services.trade_setups import past_candles
from services.trade_setups.past_candles import WHOLE_DAY, CandlesUnavailable
from services.trade_setups.saved import setups_of
from services.trade_setups.settings import complete
from utils.logging import get_logger

logger = get_logger(__name__)

#: Reaches back to the session before a day, over the longest run of holidays.
_LOOK_BACK = timedelta(days=10)


def _row(index: str, **figures: float | None) -> dict[str, Any]:
    empty: dict[str, float | None] = dict.fromkeys(("close", "previous_close", "high", "low"))
    return {"index": index, **empty, **figures}


def _today(indexes: list[str], api_key: str) -> list[dict[str, Any]]:
    found = market.prices([(index, INDEXES[index][1]) for index in indexes], api_key)
    rows = []
    for index in indexes:
        price = found.get((index, INDEXES[index][1]))
        rows.append(
            _row(index)
            if price is None
            else _row(index, close=price.last, previous_close=price.previous_close)
        )
    return rows


def _past(index: str, day: date, api_key: str) -> dict[str, Any]:
    stock = (INDEXES[index][1], index, WHOLE_DAY)
    candles = past_candles.load(stock, day - _LOOK_BACK, day, api_key)
    if candles is None or not len(past_candles.between(candles, day, day)):
        return _row(index)
    before = float(candles.close[-2]) if len(candles) > 1 else None
    return _row(
        index,
        close=float(candles.close[-1]),
        previous_close=before,
        high=float(candles.high[-1]),
        low=float(candles.low[-1]),
    )


def moves(user_id: str, day: date, now: datetime) -> tuple[list[dict[str, Any]], str | None]:
    """Each index the trader's option setups follow, as it was on a day.

    Args:
        user_id: The trader.
        day: Today, for its price now, or a day that is over.
        now: The time.

    Returns:
        A row for each index, its figures None when they are not known, and why
        they are not.
    """
    followed = {
        complete(setup["config"], "option")["option"]["index"]
        for setup in setups_of(user_id, "option", stored(now))
    }
    indexes = [index for index in INDEXES if index in followed]
    try:
        api_key = scan.api_key_for(user_id)
        if day == now.date():
            return _today(indexes, api_key), None
        return [_past(index, day, api_key) for index in indexes], None
    except (scan.ScanError, CandlesUnavailable) as error:
        return [_row(index) for index in indexes], str(error)
