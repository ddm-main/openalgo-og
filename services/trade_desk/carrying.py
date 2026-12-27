"""Keeps a winning intraday trade for swing, and judges the kept ones each morning.

The intraday trade closes first, with the reason ``kept``. Only once that has
filled are the shares bought again for delivery, so the account never holds
both. If the second order does not fill, the trade has simply closed early.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from database import trade_desk_db as store
from services.trade_desk import book, closing, opening
from services.trade_desk.context import Context, Row
from services.trade_desk.orders import Order
from services.trade_setups import keeping, manage, past_candles
from services.trade_setups.manage import ExitReason, Levels, NoTrade
from utils.trading_calendar import prev_trading_day

_BACK_DAYS = 200
#: How long after a trade closed its shares may still be bought for delivery.
_LATEST = timedelta(minutes=5)


def daily_up(symbol: str, exchange: str, now: datetime, api_key: str) -> bool | None:
    """Whether a stock's daily Supertrend is up, or None when it is not known."""
    last = prev_trading_day(now.date())
    candles = past_candles.load(
        (exchange, symbol, past_candles.WHOLE_DAY), last - timedelta(days=_BACK_DAYS), last, api_key
    )
    return None if candles is None else keeping.daily_up(candles)


def _trend(ctx: Context, row: Row) -> bool | None:
    try:
        return daily_up(row["symbol"], row["exchange"], ctx.now, ctx.api_key)
    except past_candles.CandlesUnavailable:
        return None


def _is_judged(ctx: Context, row: Row) -> bool:
    return row["state"].get("judged") == ctx.at.date().isoformat()


def _kept(ctx: Context, run_id: int) -> int:
    """How many trades a run keeps, those on their way included."""
    return sum(
        keeping.is_kept(row["config"]) or row["state"].get("closing") == ExitReason.KEPT.value
        for row in ctx.of_run(run_id)
    )


def _may_keep(ctx: Context, row: Row) -> bool:
    """Whether a trade has earned it, apart from its daily trend."""
    run_id, seen = row["run_id"], ctx.prices.get((row["symbol"], row["exchange"]))
    if seen is None or not keeping.due(row["config"], ctx.minute):
        return False
    if ctx.day(run_id).ended is not None:
        return False
    if _kept(ctx, run_id) >= row["config"]["exits"]["keep"]["most"]:
        return False
    trade, _levels = ctx.trade(row)
    return keeping.has_earned(trade, row["gross"], seen.last)


def _decide(ctx: Context, row: Row) -> bool:
    """Judge an intraday trade once, near the end of the day. True when prices were asked for."""
    if not keeping.due(row["config"], ctx.minute):
        return False
    ctx.mark(row, "judged", ctx.at.date().isoformat())
    if not _may_keep(ctx, row):
        return False
    up = _trend(ctx, row)
    if up:
        closing.close_whole(ctx, row, ExitReason.KEPT.value)
    else:
        why = "its daily prices could not be read" if up is None else "its daily trend is down"
        ctx.say(row["run_id"], f"{row['symbol']} is not kept for swing, because {why}.")
    return True


def _morning(ctx: Context, row: Row) -> bool:
    """Judge a kept trade once a day by its daily trend and age. True when prices were asked for."""
    if ctx.minute < keeping.MORNING or row["opened_at"].date() >= ctx.at.date():
        return False
    ctx.mark(row, "judged", ctx.at.date().isoformat())
    trade, _levels = ctx.trade(row)
    up = _trend(ctx, row)
    if up is None:
        ctx.alert(
            row["run_id"],
            f"The daily prices of {row['symbol']} could not be read, so its daily trend is not "
            "checked today. Its stop loss is still watched.",
        )
    reason = keeping.morning_exit(row["config"], ctx.clock(row) - trade.opened_at, up)
    if reason is not None:
        closing.close_whole(ctx, row, reason.value)
    return True


def judge(ctx: Context, busy: set[int]) -> None:
    """Decide about each trade once a day.

    One stock's daily prices are asked for in a pass, because every stop loss
    waits while the broker answers.
    """
    for row in list(ctx.trades):
        if row["status"] != "open" or row["id"] in busy or _is_judged(ctx, row):
            continue
        if row["state"].get("closing") or row["close_asked"]:
            continue
        judged = _morning if keeping.is_kept(row["config"]) else _decide
        if judged(ctx, row):
            return


def buy_again(ctx: Context, row: Row) -> None:
    """Buy for delivery what an intraday trade closed with."""
    run = ctx.runs.get(row["run_id"])
    seen = ctx.prices.get((row["symbol"], row["exchange"]))
    # Written down first, so that a stop in the middle never buys twice.
    store.change_trade(row["id"], state={**row["state"], "bought_again": True})
    if run is None or run["status"] != "on":
        return
    if seen is None:
        ctx.alert(run["id"], f"{row['symbol']} was not kept for swing: it has no live price.")
        return
    config = keeping.kept_setup(row["config"])
    sold = sum(
        order["filled"]
        for order in store.orders_of([row["id"]], "filled", "cancelled")
        if order["reason"] == ExitReason.KEPT.value
    )
    free, _by_section = opening.free_money(ctx, run["id"], config)
    quantity = keeping.quantity_kept(sold, seen.last, free)
    clock = book.clock("swing", ctx.now)
    trade = manage.open_kept(config, row["symbol"], seen.last, clock, quantity)
    if isinstance(trade, NoTrade):
        ctx.alert(run["id"], f"{row['symbol']} was not kept for swing: too little money is free.")
        return
    values = {
        **{
            name: row[name]
            for name in ("run_id", "user_id", "mode", "symbol", "exchange", "action", "side")
        },
        "signal_symbol": row["signal_symbol"],
        "signal_exchange": row["signal_exchange"],
        "product": "CNC",
        "config": config,
        "status": "opening",
        "quantity": quantity,
        "held": 0,
        "last_price": seen.last,
        "state": {**book.trade_to_dict(trade, Levels()), "why": keeping.WHY},
        "created_at": ctx.at,
    }
    # It does not count towards the day's trades: it carries on one already counted.
    opening.place(ctx, values, run["state"], Order("entry", "BUY", quantity))


def closed_to_keep(ctx: Context) -> list[Row]:
    """The trades that closed a moment ago to be kept, and are not bought again yet."""
    if not any(keeping.settings_of(setup) for setup in ctx.setups.values()):
        return []
    recent = store.closed_between(ctx.user_id, ctx.at - _LATEST, ctx.at + timedelta(seconds=1))
    return [
        row
        for row in recent
        if row["exit_reason"] == ExitReason.KEPT.value and not row["state"].get("bought_again")
    ]


__all__ = ["buy_again", "closed_to_keep", "daily_up", "judge"]
