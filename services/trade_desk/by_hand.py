"""Trades the trader places from the stock list, managed by a strategy that is running.

The page asks and the desk's own job places the trade on its next pass, through the same checks
as a signal. Requests wait in memory only: one that a restart loses was never sent.
"""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from services.risk import Side
from services.stock_filter import scan
from services.trade_desk import ai_check, market, opening, settings, signals, watching
from services.trade_desk.chart_facts import facts_of
from services.trade_desk.context import Context
from services.trade_desk.opening import Skip, Want
from services.trade_setups.manage import Levels
from services.trade_setups.past_candles import CandlesUnavailable
from services.trade_setups.rules import MARKET_OPEN
from services.trade_setups.settings import SetupError
from utils.trading_calendar import is_trading_day

#: How long a request may wait for the desk, so that an old price is never traded.
_WAITS = timedelta(minutes=1)
WHY = "you placed it yourself"


@dataclass(frozen=True, slots=True)
class Order:
    """What the trader asks for. A value left out is the strategy's own."""

    run_id: int
    symbol: str
    side: Side
    stop_pct: float | None = None
    target_pct: float | None = None
    quantity: int | None = None


_lock = threading.Lock()
#: Each trader's orders the desk has not looked at, and those it is placing now.
_asked: dict[str, list[Want]] = {}
_placing: dict[str, list[Want]] = {}


def _want(ctx: Context, order: Order) -> Want:
    """The trade asked for, at its live price, once it is clear that it can be asked for now."""
    minute = ctx.minute
    if not is_trading_day(ctx.at.date()) or not MARKET_OPEN <= minute < signals.MARKET_CLOSE:
        raise Skip("the market is closed.")
    run = ctx.runs.get(order.run_id)
    if run is None or run["status"] != "on" or run["kind"] == "option":
        raise Skip("that strategy is no longer running.")
    if run["day"] != ctx.at.date() or run["limits"] is None:
        raise Skip("the strategy has not begun its day yet. Try again in a few seconds.")
    if run["kind"] == "swing" and order.side is Side.SELL:
        raise Skip("a trade kept for days can only begin with a buy.")
    instrument = (order.symbol, "NSE")
    setup = ctx.setups[order.run_id] = signals.setup_of(run)
    ctx.prices = market.prices([instrument], ctx.api_key)
    seen = ctx.prices.get(instrument)
    if seen is None:
        raise Skip("no live price came for it. Check the name and your broker login.")
    try:
        levels = watching.levels(setup, run["kind"], instrument, ctx.now, ctx.api_key)
    except CandlesUnavailable:
        levels = Levels()
    own = {
        "stop_pct": order.stop_pct,
        "target_pct": order.target_pct,
        "quantity": order.quantity,
    }
    return Want(
        order.run_id,
        instrument,
        order.side,
        seen.last,
        ctx.at + _WAITS,
        levels,
        WHY,
        by_hand={name: value for name, value in own.items() if value is not None},
    )


def _prepared(user_id: str, order: Order, now: datetime) -> tuple[Context, Want, opening.Ready]:
    ctx = Context(user_id, scan.api_key_for(user_id), now)
    want = _want(ctx, order)
    return ctx, want, opening.ready(ctx, want)


def plan(user_id: str, order: Order, now: datetime) -> dict[str, Any]:
    """What the order would be, or why it would be refused. Nothing is saved or sent."""
    try:
        _ctx, _asked_for, ready = _prepared(user_id, order, now)
    except Skip as skip:
        return {"refused": opening.sentence(skip)}
    trade = ready.trade
    price, stop, target = trade.risk.entry_price, trade.stop, trade.risk.target_price
    if stop is None:
        return {"refused": opening.sentence(Skip(opening.NOT_OPENED["no_stop"]))}

    def away(level: float) -> float:
        return round(abs(level - price) / price * 100, 4)

    return {
        "refused": None,
        "price": round(price, 2),
        "quantity": trade.quantity,
        "amount": round(price * trade.quantity, 2),
        "stop": round(stop, 2),
        "stop_pct": away(stop),
        "target": None if target is None else round(target, 2),
        "target_pct": None if target is None else away(target),
        "risk": round(abs(price - stop) * trade.quantity, 2),
    }


def opinion(user_id: str, order: Order, now: datetime) -> dict[str, Any]:
    """What the AI check says about an order, for the trader to decide by.

    ``state`` is off, asking (ask again soon), none (no AI answered) or answered.
    """
    config = settings.load(user_id)
    if not config["ai_check"]:
        return {"state": "off"}

    def facts() -> str:
        ctx, want, ready = _prepared(user_id, order, now)
        return facts_of(ctx, want, ready)

    try:
        said = ai_check.ask((user_id, order), facts, settings.opinions_needed(config))
    except (ai_check.NoAnswer, Skip):
        return {"state": "none"}
    return {"state": "asking"} if said is None else {"state": "answered", **asdict(said)}


def ask(user_id: str, order: Order, now: datetime) -> None:
    """Hand an order the trader confirmed to the desk.

    Raises:
        SetupError: When it would be refused or is already asked for; the message is for the trader.
    """
    try:
        _ctx, want, _ready = _prepared(user_id, order, now)
    except Skip as skip:
        raise SetupError(opening.sentence(skip)) from skip
    with _lock:
        for other in (*_asked.get(user_id, ()), *_placing.get(user_id, ())):
            same = (other.run_id, other.instrument) == (want.run_id, want.instrument)
            if same and other.until >= want.until - _WAITS:
                raise SetupError("This order is already on its way.")
        _asked.setdefault(user_id, []).append(want)


def waiting(user_id: str, at: datetime) -> list[str]:
    """The stocks whose order the desk has still to place."""
    with _lock:
        wants = (*_asked.get(user_id, ()), *_placing.get(user_id, ()))
        return sorted({want.instrument[0] for want in wants if want.until >= at})


def take(user_id: str) -> list[Want]:
    """The orders to place in this pass, each handed over once. ``waiting`` lists them until ``done``."""
    with _lock:
        _placing[user_id] = _asked.pop(user_id, [])
        return list(_placing[user_id])


def done(user_id: str) -> None:
    """Forget the orders ``take`` handed over."""
    with _lock:
        _placing.pop(user_id, None)
