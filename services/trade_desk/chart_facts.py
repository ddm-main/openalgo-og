"""What the AI check is told about a trade: its prices, its reason and its latest candles.

It goes to a company outside, so it holds nothing about the trader: no name, no account, no money
total, and not the name they gave the strategy.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from database import stock_filter_db
from services.stock_filter.clock import IST
from services.trade_desk import live_candles, market
from services.trade_desk.market import Instrument, Price
from services.trade_setups import cost, manage, past_candles
from services.trade_setups.manage import Trade
from services.trade_setups.rules import Candles
from utils.trading_calendar import prev_trading_day

if TYPE_CHECKING:
    from services.trade_desk.context import Context, Row
    from services.trade_desk.opening import Ready, Want

_NIFTY: Instrument = ("NIFTY", "NSE_INDEX")
#: The candles shown: two hours of five minutes, or a month and a half of days.
_SHOWN = 24
_DAYS_SHOWN = 30


def _candles(ctx: Context, run_id: int, instrument: Instrument) -> Candles | None:
    """The newest candles already here. Those of today are never asked of the broker for this."""
    if ctx.runs[run_id]["kind"] != "swing":
        return live_candles.newest.look(instrument, 5, int(ctx.now.timestamp()))
    symbol, exchange = instrument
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


def _moved(price: Price | None) -> str | None:
    """How far a price is from the last day's close, or None when that is not known."""
    if price is None or not price.previous_close:
        return None
    return f"{(price.last / price.previous_close - 1) * 100:+.2f}%"


def _market(ctx: Context, run_id: int, instrument: Instrument) -> list[str]:
    """The day so far: the stock's own move, NIFTY's, and what is known about the company."""
    nifty = ctx.prices.get(_NIFTY) or market.prices([_NIFTY], ctx.api_key).get(_NIFTY)
    moves = {instrument[0]: _moved(ctx.prices.get(instrument)), _NIFTY[0]: _moved(nifty)}
    lines = [f"{name} today: {move}" for name, move in moves.items() if move is not None]
    if ctx.runs[run_id]["kind"] != "option":
        figures = stock_filter_db.fundamentals_of(instrument[0]) or {}
        if figures:
            said = ", ".join(f"{name} {value:g}" for name, value in figures.items())
            lines.append(f"Company figures: {said}")
    return lines


def _charges(ctx: Context, run_id: int, trade: Trade) -> str | None:
    paid, share = manage.charges_share(trade, cost.charges(ctx.runs[run_id]["kind"]))
    if not math.isfinite(share):
        return None
    return f"Charges: {paid:.2f} rupees, {share:.0f}% of what the target makes"


def facts_of_more(ctx: Context, row: Row, quantity: int) -> str:
    """The question about buying more of a trade that is open and winning."""
    trade, _levels = ctx.trade(row)
    instrument = (row["signal_symbol"], row["signal_exchange"])
    price = ctx.prices[row["symbol"], row["exchange"]].last
    lines = [
        f"Trade: {row['action']} {quantity} more {row['symbol']} on {row['exchange']} "
        f"at {price:.2f}",
        f"Already held: {row['held']}, opened at {row['entry_price']:.2f}, and it is winning",
        f"Time now: {ctx.now:%d %b %Y %H:%M} IST. The market closes at 15:30.",
        "Stop loss of the whole trade: " + ("none" if trade.stop is None else f"{trade.stop:.2f}"),
        *_market(ctx, row["run_id"], instrument),
        *_table(_candles(ctx, row["run_id"], instrument)),
    ]
    return "\n".join(lines)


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
        f"Score of the signal, from 0 to 100: {want.score:.0f}" if want.score is not None else None,
        _charges(ctx, want.run_id, trade),
        *_market(ctx, want.run_id, want.instrument),
        *_table(_candles(ctx, want.run_id, want.instrument)),
    ]
    return "\n".join(line for line in lines if line is not None)
