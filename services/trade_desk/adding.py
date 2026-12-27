"""Buys more of an open trade that is winning, when its setup allows it."""

from __future__ import annotations

from datetime import timedelta

from database import trade_desk_db as store
from services.trade_desk import closing, contracts, market, orders
from services.trade_desk.context import Context, Row, account_of, direction, judged
from services.trade_desk.opening import Skip, free_money, spread_allows
from services.trade_desk.orders import Order
from services.trade_setups import manage, simulate

#: Seconds an order to buy more may wait to fill before the rest of it is cancelled.
_WAIT = 30
#: Seconds before a refused order to buy more may be followed by another.
_RETRY_AFTER = 900


def _may_grow(ctx: Context, row: Row) -> bool:
    """Whether a trade is in a state to be added to, whatever its price."""
    run, times = ctx.runs[row["run_id"]], row["config"]["times"]
    if row["status"] != "open" or row["state"].get("closing") or row["close_asked"]:
        return False
    if run["status"] != "on" or ctx.day(run["id"]).ended is not None:
        return False
    if "square_off" in times and not simulate.may_enter_at(times, ctx.minute):
        return False
    out = store.orders_of([row["id"]], "sending", "working", "unknown")
    return all(order["kind"] == "stop" for order in out)


def take(ctx: Context, row: Row) -> None:
    """Send the order that buys more of a trade, if it has gained enough at the price now."""
    if not _may_grow(ctx, row):
        return
    setup, instrument = row["config"], (row["symbol"], row["exchange"])
    own, seen = ctx.prices.get(instrument), ctx.prices.get(judged(row))
    if own is None or seen is None:
        return
    trade, _levels = ctx.trade(row)
    if not manage.may_add(trade, seen.last, setup["exits"]):
        return
    if closing.refused_lately(row, ctx, "add", _RETRY_AFTER):
        return
    try:
        spread_allows(setup["entry"], own)
        if "option" in setup and not contracts.may_buy_now(row["symbol"], setup["option"], ctx.now):
            raise Skip("it is too late on its expiry day.")
    except Skip as skip:
        ctx.say(row["run_id"], f"Did not buy more {row['symbol']}: {skip}")
        return
    free, _by_section = free_money(ctx, row["run_id"], setup)
    if "option" in setup:
        quantity = manage.lots_to_add(setup, market.contract(instrument)[1], own.last, free)
    else:
        quantity = manage.shares_to_add(setup, trade, own.last, free)
    if quantity < 1:
        if not row["state"].get("no_money"):
            ctx.mark(row, "no_money", True)
            ctx.say(
                row["run_id"],
                f"{row['symbol']} is winning, but the money you allow leaves no room to buy more.",
            )
        return
    _send(ctx, row, quantity)


def _send(ctx: Context, row: Row, quantity: int) -> None:
    order = Order("add", row["action"], quantity, cancel_at=ctx.at + timedelta(seconds=_WAIT))
    sent = orders.send(row, order, account_of(ctx.runs[row["run_id"]], ctx.api_key), ctx.at)
    if sent.unknown:
        ctx.change(row, status="check")
        ctx.alert_once(
            row,
            f"Your broker did not answer the order to buy more {row['symbol']}. OpenAlgo is "
            "checking whether it went through. Check your broker's positions too.",
        )
    elif not sent.ok:
        ctx.alert(
            row["run_id"],
            f"The order to buy more {row['symbol']} was refused: {sent.problem} The trade carries "
            "on as it was.",
        )


def answered(ctx: Context, row: Row, order: Row) -> None:
    """The trader said the trade is held: work out whether the unanswered order bought more of it."""
    net = closing.net_now(ctx, row)
    if net is not None and (net - ctx.expected_net(row)) * direction(row) == order["quantity"]:
        store.change_order(order["id"], status="filled", filled=order["quantity"])
        closing.grew(ctx, row, order["quantity"], row["last_price"])
        return
    ctx.alert(
        row["run_id"],
        f"The {order['quantity']} more {row['symbol']} OpenAlgo tried to buy are not counted in "
        f"this trade, which holds {row['held']}. If your broker shows more, close the rest there.",
    )
