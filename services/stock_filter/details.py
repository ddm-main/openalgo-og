"""Everything known about one stock: NSE's figures, its daily chart, and the uploaded figures."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from database import stock_filter_db as store
from services.stock_filter import scan
from services.stock_filter.filters import AVERAGE_DAYS, MIN_HISTORY_DAYS
from services.trade_setups import past_candles, rules
from utils.logging import get_logger
from utils.trading_calendar import prev_trading_day

logger = get_logger(__name__)

_CHART_DAYS = 400
_RSI = 14
_SUPERTREND = (10, 3.0)
_AVERAGES = (20, 50, 200)


def _chart(symbol: str, now: datetime, api_key: str) -> dict[str, Any]:
    """What the last finished day of the daily chart shows; a figure it is too short for is None."""
    last = prev_trading_day(now.date())
    candles = past_candles.load(
        ("NSE", symbol, past_candles.WHOLE_DAY), last - timedelta(days=_CHART_DAYS), last, api_key
    )
    if candles is None or not len(candles):
        raise scan.ScanError("Your broker sent no past prices for this stock.")
    count, close = len(candles), candles.close
    return {
        "date": datetime.fromtimestamp(int(candles.time[-1]), now.tzinfo).date().isoformat(),
        "averages": [
            {
                "days": days,
                "value": round(float(close[-days:].mean()), 2) if count >= days else None,
            }
            for days in _AVERAGES
        ],
        "rsi": round(float(rules.rsi(close, _RSI)[-1]), 1) if count > _RSI else None,
        "supertrend_up": (
            bool(rules.supertrend(candles, *_SUPERTREND)[1][-1])
            if count >= _SUPERTREND[0] * 3
            else None
        ),
    }


def _nse(symbol: str) -> dict[str, Any] | None:
    days = sorted((day for day, held in store.loaded_dates().items() if held > 0), reverse=True)
    row = store.share_on(days[0], symbol) if days else None
    if row is None:
        return None
    average = store.share_averages(days[:AVERAGE_DAYS]).get(symbol)
    if average is not None and average.days < MIN_HISTORY_DAYS:
        average = None
    return {
        "date": days[0].isoformat(),
        "name": row.name,
        "close": row.close,
        "previous_close": row.previous_close,
        "volume": row.volume,
        "high_52w": row.high_52w,
        "low_52w": row.low_52w,
        "market_cap": row.market_cap,
        "average_volume": float(average.volume) if average is not None else None,
        "average_traded_value": float(average.traded_value) if average is not None else None,
        "delivery_pct": store.deliveries_on(days[0]).get(symbol),
        "events": [
            {"date": day.isoformat(), "purpose": purpose}
            for day, purpose in store.price_changes_of(symbol)
        ],
    }


def of(user_id: str, symbol: str, now: datetime) -> dict[str, Any]:
    """One stock's details. A part that cannot be had is None, with why.

    Raises:
        ScanError: When nothing at all is known about the stock.
    """
    nse, own = _nse(symbol), store.fundamentals_of(symbol)
    chart, problem = None, None
    try:
        chart = _chart(symbol, now, scan.api_key_for(user_id))
    except (scan.ScanError, past_candles.CandlesUnavailable) as error:
        problem = str(error)
    if nse is None and own is None and chart is None:
        raise scan.ScanError("Nothing is known about that stock. Load NSE data first.")
    return {
        "symbol": symbol,
        "nse": nse,
        "chart": chart,
        "chart_problem": problem,
        # A list, because the server sorts an object's names.
        "company": [{"name": name, "value": value} for name, value in (own or {}).items()],
    }
