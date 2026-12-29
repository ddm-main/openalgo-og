"""What the AI check is told about a trade: its prices, its reason and its latest candles.

It goes to a company outside, so it holds nothing about the trader: no name, no account, no money
total, and not the name they gave the strategy.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from services.stock_filter.clock import IST
from services.trade_desk import live_candles
from services.trade_setups import past_candles
from services.trade_setups.rules import Candles
from utils.trading_calendar import prev_trading_day

if TYPE_CHECKING:
    from services.trade_desk.context import Context
    from services.trade_desk.opening import Ready, Want

#: The candles shown: two hours of five minutes, or a month and a half of days.
_SHOWN = 24
_DAYS_SHOWN = 30


def _candles(ctx: Context, want: Want) -> Candles | None:
    """The newest candles already here. Those of today are never asked of the broker for this."""
    if ctx.runs[want.run_id]["kind"] != "swing":
        return live_candles.newest.look(want.instrument, 5, int(ctx.now.timestamp()))
    symbol, exchange = want.instrument
    last = prev_trading_day(ctx.now.date())
    try:
        return past_candles.load(
            (exchange, symbol, past_candles.WHOLE_DAY),
            last - timedelta(days=_DAYS_SHOWN * 2),
            last,
            ctx.api_key,
        )
    except past_candles.CandlesUnavailable:
        return None


def _table(candles: Candles | None) -> list[str]:
    if candles is None or not len(candles):
        return ["Recent candles: not available"]
    daily = candles.minutes == past_candles.WHOLE_DAY
    shown = _DAYS_SHOWN if daily else _SHOWN
    lines = [f"Recent {'daily' if daily else f'{candles.minutes} minute'} candles, oldest first:"]
    lines.append("time,open,high,low,close,volume")
    for index in range(max(0, len(candles) - shown), len(candles)):
        begun = datetime.fromtimestamp(int(candles.time[index]), IST)
        prices = (candles.open, candles.high, candles.low, candles.close)
        lines.append(
            f"{begun:{'%d %b' if daily else '%d %b %H:%M'}},"
            + ",".join(f"{price[index]:.2f}" for price in prices)
            + f",{candles.volume[index]:.0f}"
        )
    return lines


def facts_of(ctx: Context, want: Want, found: Ready) -> str:
    """The question about one trade."""
    trade, buying = found.trade, found.buying
    symbol, exchange = buying.instrument
    entry, target = trade.risk.entry_price, trade.risk.target_price
    ends = found.setup["times"].get("square_off")
    # An option's stop loss and target are prices of the index when the strategy says so.
    by_index = found.setup.get("option", {}).get("judge_by") == "index"
    judged = want.instrument[0] if by_index else symbol
    lines = [
        f"Trade: {buying.action} {trade.quantity} {symbol} on {exchange}",
        f"Time now: {ctx.now:%d %b %Y %H:%M} IST. The market closes at 15:30.",
        "Kept: " + (f"until {ends} today at the latest" if ends else "for several days"),
        f"Signal: {want.side.value} {want.instrument[0]} at {want.price:.2f}"
        + (f", because {want.why}" if want.why else ""),
        f"Entry, a price of {judged}: {entry:.2f}",
        "Stop loss: " + ("none" if trade.stop is None else f"{trade.stop:.2f}"),
        "Target: " + ("none" if target is None else f"{target:.2f}"),
        *_table(_candles(ctx, want)),
    ]
    return "\n".join(lines)
