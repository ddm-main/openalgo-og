"""Follows a trade from the fill that opened it to the one that closes it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from services.agent.data_text import indian_grouped
from services.risk import Side
from services.risk.day_limits import trade_closed, trade_undone
from services.trade_desk import book, market, orders
from services.trade_desk.context import Context, Row, account_of, direction, judged
from services.trade_desk.orders import Order, Outcome
from services.trade_setups import manage
from services.trade_setups.keeping import is_kept
from services.trade_setups.manage import ExitReason
from services.trade_setups.settings import minutes_of
from utils.logging import get_logger

logger = get_logger(__name__)

#: Seconds before a refused exit is sent again.
RETRY_EXIT_AFTER = 15
#: Seconds before a stop order the exchange refused is tried again.
RETRY_STOP_AFTER = 300
#: Seconds before the stop order at the exchange is moved again.
MOVE_STOP_AFTER = 60
#: Seconds a trade is without a live price before the trader is told.
TELL_NO_PRICE_AFTER = 30
#: How far the stop loss must have moved, in percent of it, for its order to follow.
_WORTH_MOVING_PCT = 0.2
#: How long the broker's list of positions may take to show a new fill.
_POSITION_SETTLES = 60
#: A stop order for an option accepts a price this far below its trigger, in percent.
#: Exchanges take no market stop orders in options.
_OPTION_STOP_ROOM_PCT = 10


#: The orders that make a trade bigger: the one that opens it, and any that buy more.
_BUYS = ("entry", "add")


def _other(action: str) -> str:
    return "SELL" if action == "BUY" else "BUY"


def words_for(reason: str) -> str:
    return {
        "stop": "the stop loss was hit",
        "trailing_stop": "the trailing stop was hit",
        "target": "the target was reached",
        "part": "part of it reached its price",
        "opposite": "the opposite signal came",
        "time_limit": "the time limit passed",
        "square_off": "it was time to close for the day",
        "day_limit": "a daily limit was reached",
        "by_hand": "you closed it",
        "elsewhere": "it was closed outside this strategy",
        "review": "the morning review said to exit",
        "kept": "it is winning and is bought again to keep for swing",
        "daily_trend": "the daily Supertrend turned down",
    }.get(reason, reason)


def risk_of(row: Mapping[str, Any]) -> float | None:
    """What the whole trade loses at its first stop loss, or the one set when more was bought."""
    if row["entry_price"] is None or row["first_stop"] is None:
        return None
    if judged(row) != (row["symbol"], row["exchange"]):
        # An index level does not say what the option would then cost.
        return None
    buys = row["state"].get("buys")
    if buys and buys["added"]:
        return float(buys["risk"])
    lost = (row["entry_price"] - row["first_stop"]) * row["quantity"] * direction(row)
    return float(max(lost, 0.0))


def opened_words(row: Mapping[str, Any]) -> str:
    """One line on a trade that opened: the amount, the reason, and what it risks."""
    done = "Bought" if row["action"] == "BUY" else "Sold"
    paid, quantity = row["entry_price"], row["quantity"]
    line = f"{done} {quantity} {row['symbol']} at {paid:.2f} ({indian_grouped(round(paid * quantity))} rupees)"
    why = row["state"].get("why")
    line += f" because {why}." if why else "."
    risk = row["state"]["risk"]
    levels = [f"Stop loss {row['first_stop']:.2f}"]
    if risk.get("target_price") is not None:
        levels.append(f"target {risk['target_price']:.2f}")
    follows = judged(row)
    if follows != (row["symbol"], row["exchange"]):
        levels[0] += f" on {follows[0]}"
    at_risk = risk_of(row)
    if at_risk is not None:
        levels.append(f"{indian_grouped(round(at_risk))} rupees at risk")
    return f"{line} {', '.join(levels)}."


# --- Fills ---------------------------------------------------------------------


def opened(ctx: Context, row: Row, quantity: int, average: float | None) -> None:
    """The entry filled: the price paid decides the stop loss and target."""
    planned, levels = ctx.trade(row)
    paid = average or row["last_price"] or planned.risk.entry_price
    seen = ctx.prices.get(judged(row))
    own = judged(row) == (row["symbol"], row["exchange"])
    price = paid if own else (seen.last if seen is not None else planned.risk.entry_price)
    lot = market.contract((row["symbol"], row["exchange"]))[1] if "option" in row["config"] else 1
    trade = manage.at_fill(row["config"], planned, price, quantity, ctx.clock(row), levels, lot)
    charges = market.charge(
        (row["symbol"], row["exchange"]), row["product"], row["action"], paid * quantity
    )
    ctx.change(
        row,
        status="open",
        quantity=quantity,
        held=quantity,
        entry_price=paid,
        last_price=paid,
        first_stop=trade.stop,
        charges=charges,
        opened_at=ctx.at,
        note="",
        state={
            **book.trade_to_dict(trade, levels),
            **{name: row["state"][name] for name in ("why", "score", "ai") if name in row["state"]},
        },
    )
    ctx.tell(row["run_id"], opened_words(row), opened=True)


def grew(ctx: Context, row: Row, quantity: int, average: float | None) -> None:
    """More of an open trade was filled: one average price and one stop loss for all of it."""
    trade, levels = ctx.trade(row)
    paid = average or row["last_price"] or row["entry_price"]
    own = judged(row) == (row["symbol"], row["exchange"])
    seen = ctx.prices.get(judged(row))
    price = paid if own else (seen.last if seen is not None else trade.risk.entry_price)
    manage.add(trade, price, quantity)
    held = row["held"] + quantity
    ctx.change(
        row,
        quantity=row["quantity"] + quantity,
        held=held,
        entry_price=(row["entry_price"] * row["held"] + paid * quantity) / held,
        last_price=paid,
        charges=row["charges"]
        + market.charge(
            (row["symbol"], row["exchange"]), row["product"], row["action"], paid * quantity
        ),
        note="",
    )
    ctx.keep(row, trade, levels)
    ctx.tell(row["run_id"], _grew_words(row, quantity, paid), more=True)


def _grew_words(row: Mapping[str, Any], quantity: int, paid: float) -> str:
    done = "Bought" if row["action"] == "BUY" else "Sold"
    follows, stop = judged(row), row["state"]["risk"]["stop_price"]
    on = "" if follows == (row["symbol"], row["exchange"]) else f" on {follows[0]}"
    at_risk = risk_of(row)
    risked = "" if at_risk is None else f", {indian_grouped(round(at_risk))} rupees at risk"
    return (
        f"{done} {quantity} more {row['symbol']} at {paid:.2f} "
        f"({indian_grouped(round(paid * quantity))} rupees) because the trade is winning and its "
        f"entry rules still agree. Now {row['held']} at an average of {row['entry_price']:.2f}. "
        f"Stop loss {stop:.2f}{on}{risked}."
    )


def never_opened(ctx: Context, row: Row, words: str) -> None:
    """The entry did not fill, so it does not count towards the day."""
    state = ctx.day(row["run_id"])
    if not is_kept(row["config"]):
        state = trade_undone(state, row["signal_symbol"])
    values = {"status": "missed", "note": words[:500], "closed_at": ctx.at, "held": 0}
    _end(ctx, row, state, values)
    ctx.say(row["run_id"], f"Did not open {row['symbol']}: {words}")


def _end(ctx: Context, row: Row, state: Any, values: dict[str, Any]) -> None:
    stored_state = book.state_to_dict(state)
    store.end_trade(row["id"], row["run_id"], stored_state, values)
    row.update(values)
    ctx.runs[row["run_id"]]["state"] = stored_state
    ctx.trades = [other for other in ctx.trades if other["id"] != row["id"]]


def reduced(ctx: Context, row: Row, quantity: int, price: float, reason: str) -> None:
    """Some or all of a trade was closed at a price."""
    quantity = min(quantity, row["held"])
    if quantity <= 0:
        return
    gross = row["gross"] + (price - row["entry_price"]) * quantity * direction(row)
    charges = row["charges"] + market.charge(
        (row["symbol"], row["exchange"]), row["product"], _other(row["action"]), price * quantity
    )
    held = row["held"] - quantity
    done = f"Closed {quantity} {row['symbol']} at {price:.2f} because {words_for(reason)}."
    buying = held == 0 and _add_is_out(row)
    if held > 0 or buying:
        trade, levels = ctx.trade(row)
        trade.quantity = held
        ctx.change(row, held=held, gross=gross, charges=charges, last_price=price)
        ctx.keep(row, trade, levels)
        if buying:
            # What that order still buys has to be closed too, so the trade does not end yet.
            ctx.mark(row, "closing", reason)
        ctx.tell(row["run_id"], done)
        return
    row.update(gross=gross, charges=charges, last_price=price)
    _finish(ctx, row, reason, done)


def _add_is_out(row: Row) -> bool:
    out = store.orders_of([row["id"]], "sending", "working", "unknown")
    return any(order["kind"] == "add" for order in out)


def _finish(ctx: Context, row: Row, reason: str, done: str) -> None:
    """Nothing of a trade is left: end it and count it towards the day."""
    run_id, net = row["run_id"], row["gross"] - row["charges"]
    state = ctx.day(run_id)
    if not is_kept(row["config"]):
        state = trade_closed(
            state,
            ctx.limits(run_id),
            row["signal_symbol"],
            net,
            manage.hit_stop(reason, row["gross"]),
            ctx.clock(row),
        )
    _end(
        ctx,
        row,
        state,
        {
            "status": "closed",
            "held": 0,
            "gross": row["gross"],
            "charges": row["charges"],
            "last_price": row["last_price"],
            "exit_reason": reason,
            "closed_at": ctx.at,
            "close_asked": False,
            "note": "",
        },
    )
    ended = f"made {net:.2f}" if net >= 0 else f"lost {-net:.2f}"
    ctx.tell(run_id, f"{done} It {ended} rupees after charges.")


def not_grown(ctx: Context, row: Row, why: str) -> None:
    """An order to buy more did not fill. The trade carries on, or ends if the rest has closed."""
    ctx.say(row["run_id"], f"Did not buy more {row['symbol']}: {why}")
    if row["held"] == 0:
        _finish(ctx, row, row["state"]["closing"], f"{row['symbol']} is closed.")


# --- Orders that are out -----------------------------------------------------------


def _settle_buy(ctx: Context, row: Row, order: Row, outcome: Outcome) -> None:
    """An order that opens a trade, or buys more of one."""
    if outcome.status != "working":
        filled, missed = (grew, not_grown) if order["kind"] == "add" else (opened, never_opened)
        if outcome.filled > 0:
            filled(ctx, row, outcome.filled, outcome.average)
        else:
            missed(ctx, row, outcome.problem or "the order was not filled in time.")
        return
    stopping = ctx.runs[row["run_id"]]["status"] != "on" or row["close_asked"]
    stopping = stopping or bool(row["state"].get("closing"))
    late = order["cancel_at"] is not None and ctx.at >= order["cancel_at"]
    # Part of a limit order is a position without a stop loss, so the rest is not waited for.
    if outcome.filled > 0 or stopping or late:
        orders.cancel(order, account_of(ctx.runs[row["run_id"]], ctx.api_key))
        store.change_order(order["id"], cancel_at=ctx.at + timedelta(seconds=RETRY_EXIT_AFTER))


def _settle_exit(ctx: Context, row: Row, order: Row, outcome: Outcome) -> None:
    if outcome.status == "working":
        if order["kind"] == "exit" and ctx.seconds_since(order["sent_at"]) > RETRY_STOP_AFTER / 5:
            ctx.alert_once(
                row,
                f"The order closing {row['symbol']} is still waiting at your broker. "
                "Check it in your broker's order book.",
            )
        return
    if outcome.filled > 0:
        price = outcome.average or row["last_price"] or row["entry_price"]
        reason = order["reason"] or ExitReason.STOP.value
        reduced(ctx, row, outcome.filled, price, reason)
    elif outcome.status == "refused" and order["kind"] == "exit":
        why = outcome.problem or "no reason given"
        ctx.alert_once(
            row, f"Your broker refused the order closing {row['symbol']}: {why}. Trying again."
        )


def settle(ctx: Context, row: Row, order: Row) -> Outcome | None:
    """Learn what became of one order that is out, and act on it."""
    account = account_of(ctx.runs[row["run_id"]], ctx.api_key)
    outcome = orders.look_up(order, account, ctx.at)
    if outcome is None:
        if order["sent_at"].date() >= ctx.at.date():
            return None
        # An order lasts one day. A stop order simply ends; the others must be looked into.
        if order["kind"] != "stop":
            store.change_order(order["id"], status="unknown")
            return None
        outcome = Outcome("cancelled", 0, None)
    store.change_order(
        order["id"],
        status=outcome.status,
        filled=outcome.filled,
        average=outcome.average,
        note=(outcome.problem or order["note"])[:500],
    )
    order["status"] = outcome.status
    if order["kind"] in _BUYS:
        _settle_buy(ctx, row, order, outcome)
    else:
        _settle_exit(ctx, row, order, outcome)
    return outcome


def net_now(ctx: Context, row: Mapping[str, Any]) -> int | None:
    account = account_of(ctx.runs[row["run_id"]], ctx.api_key)
    held = market.net_held(account.mode, row["product"], ctx.api_key, account.binding)
    return None if held is None else held[row["symbol"], row["exchange"]]


def look_into(ctx: Context, row: Row, order: Row) -> None:
    """Work out from the position whether an order that got no answer was carried out.

    Only an exact match decides. Anything else is left for the trader, because
    sending the order again could open a second position.
    """
    age = ctx.seconds_since(order["sent_at"])
    if age < RETRY_EXIT_AFTER or int(age) % RETRY_EXIT_AFTER > 3:  # noqa: PLR2004 - one pass in five
        return
    net = net_now(ctx, row)
    change = None if net is None else (net - ctx.expected_net(row)) * direction(row)
    price = row["last_price"] or order["price"]
    entry = order["kind"] in _BUYS
    if change == (order["quantity"] if entry else -order["quantity"]) and price:
        store.change_order(order["id"], status="filled", filled=order["quantity"], average=price)
        ctx.change(row, status="open")
        if entry:
            filled = grew if order["kind"] == "add" else opened
            filled(ctx, row, order["quantity"], price)
        else:
            reduced(ctx, row, order["quantity"], price, order["reason"] or ExitReason.STOP.value)
        return
    if change == 0 and order["pricetype"] == "MARKET":
        store.change_order(order["id"], status="refused")
        if order["kind"] == "add":
            ctx.change(row, status="open")
            not_grown(ctx, row, "your broker did not carry out the order.")
        elif entry:
            never_opened(ctx, row, "your broker has no such position.")
        else:
            ctx.change(row, status="open")
        return
    if row["status"] != "check":
        ctx.change(row, status="check")
    ctx.alert_once(
        row,
        f"OpenAlgo got no clear answer for an order in {row['symbol']} and is not watching its "
        "stop loss. Check your broker's positions, then answer on the Run Strategies page.",
    )


# --- Sending -------------------------------------------------------------------------


def _nothing_else_out(ctx: Context, row: Row) -> bool:
    """Take back the stop order, and an order buying more, before closing: neither may fill after."""
    for order in store.orders_of([row["id"]], "working"):
        if order["kind"] not in ("stop", "add"):
            continue
        orders.cancel(order, account_of(ctx.runs[row["run_id"]], ctx.api_key))
        outcome = settle(ctx, row, order)
        if outcome is None or outcome.status == "working":
            if order["kind"] == "add":
                return False
            if ctx.seconds_since(order["sent_at"]) > MOVE_STOP_AFTER:
                ctx.alert_once(
                    row,
                    f"The stop order for {row['symbol']} could not be taken back yet, so its "
                    "closing order is waiting. The stop order still protects it.",
                )
            return False
    return row["held"] > 0


def _still_there(ctx: Context, row: Row, quantity: int) -> int | None:
    """How much of a trade the account really holds, or None when it cannot be known."""
    bought = [
        order["sent_at"]
        for order in store.orders_of([row["id"]], "filled", "cancelled")
        if order["kind"] == "add" and order["filled"] > 0
    ]
    latest = max(
        [*bought, *([row["opened_at"]] if row["opened_at"] is not None else [])], default=None
    )
    if latest is not None and ctx.seconds_since(latest) < _POSITION_SETTLES:
        return quantity
    net = net_now(ctx, row)
    if net is None:
        return None
    gone = max(0, (ctx.expected_net(row) - net) * direction(row))
    return max(0, min(quantity, row["held"] - gone))


def refused_lately(row: Row, ctx: Context, kind: str, seconds: int) -> bool:
    last = [order for order in store.orders_of([row["id"]], "refused") if order["kind"] == kind]
    return bool(last) and ctx.seconds_since(last[-1]["sent_at"]) < seconds


def _closed_elsewhere(ctx: Context, row: Row) -> None:
    if row["product"] == "CNC":
        # Shares on their way to the demat account can be missing from both lists for a day.
        ctx.change(row, status="check")
        ctx.alert_once(
            row,
            f"Your broker does not show {row['symbol']}, so its closing order was not sent. "
            "Check your holdings, then answer on the Run Strategies page.",
        )
        return
    price = row["last_price"] or row["entry_price"]
    ctx.alert(
        row["run_id"],
        f"{row['symbol']} was already closed outside this strategy. It is counted at the last "
        f"price, {price:.2f}.",
    )
    reduced(ctx, row, row["held"], price, ExitReason.ELSEWHERE.value)


def send_exit(ctx: Context, row: Row, quantity: int, reason: str) -> bool:
    """Send the order that closes some or all of a trade. True once the broker has it."""
    if refused_lately(row, ctx, "exit", RETRY_EXIT_AFTER) or not _nothing_else_out(ctx, row):
        return False
    there = _still_there(ctx, row, quantity)
    if there == 0:
        _closed_elsewhere(ctx, row)
        return False
    # A position that cannot be read is still closed: leaving it open is the greater risk.
    quantity = min(quantity, row["held"]) if there is None else there
    sent = orders.send(
        row,
        Order("exit", _other(row["action"]), quantity, reason),
        account_of(ctx.runs[row["run_id"]], ctx.api_key),
        ctx.at,
    )
    if sent.unknown:
        ctx.change(row, status="check")
        ctx.alert_once(
            row,
            f"Your broker did not answer the order closing {row['symbol']}. OpenAlgo is checking "
            "whether it went through. Check your broker's positions too.",
        )
    elif not sent.ok:
        ctx.alert_once(
            row, f"The order closing {row['symbol']} was refused: {sent.problem} Trying again."
        )
    return sent.ok


def keep_stop_order(ctx: Context, row: Row) -> None:
    """Have a stop order at the exchange, just beyond the stop loss OpenAlgo watches itself."""
    wanted = row["config"]["exits"]["exchange_stop"]
    trade, _levels = ctx.trade(row)
    instrument = (row["symbol"], row["exchange"])
    if not wanted["on"] or trade.stop is None or judged(row) != instrument:
        return
    step, _lot = market.contract(instrument)
    beyond = 1 - direction(row) * wanted["beyond_pct"] / 100
    trigger = market.to_step(trade.stop * beyond, step, up=row["action"] == "SELL")
    account = account_of(ctx.runs[row["run_id"]], ctx.api_key)
    out = [order for order in store.orders_of([row["id"]], "working") if order["kind"] == "stop"]
    if out:
        moved = (trigger - out[-1]["price"]) * direction(row)
        worth = trigger * _WORTH_MOVING_PCT / 100
        # Only the trader widens a stop loss, and the old order would close the trade too early.
        widened = moved < -step
        # After more was bought, the order at the exchange covers too few.
        too_few = out[-1]["quantity"] != row["held"]
        if (
            too_few
            or widened
            or (moved > worth and ctx.seconds_since(out[-1]["sent_at"]) > MOVE_STOP_AFTER)
        ):
            orders.cancel(out[-1], account)
        return
    if refused_lately(row, ctx, "stop", RETRY_STOP_AFTER):
        return
    option = "option" in row["config"]
    limit = market.to_step(trigger * (1 - _OPTION_STOP_ROOM_PCT / 100), step, up=False)
    sent = orders.send(
        row,
        Order(
            "stop",
            _other(row["action"]),
            row["held"],
            ExitReason.STOP.value,
            pricetype="SL" if option else "SL-M",
            price=limit if option else 0.0,
            trigger=trigger,
        ),
        account,
        ctx.at,
    )
    if not sent.ok:
        ctx.alert_once(
            row,
            f"The stop order for {row['symbol']} at the exchange was not placed: {sent.problem} "
            "OpenAlgo still watches the stop loss itself.",
        )


# --- One open trade ------------------------------------------------------------------------


def _apply_change(ctx: Context, row: Row) -> None:
    """Move a stop loss or target the trader edited, if it still makes sense at this price."""
    asked = row["change_asked"]
    if not asked:
        return
    ctx.change(row, change_asked=None)
    trade, levels = ctx.trade(row)
    seen = ctx.prices.get(judged(row))
    stop, target = asked.get("stop"), asked.get("target")
    if seen is None or not levels_make_sense(trade.risk.side, seen.last, stop, target):
        ctx.alert(row["run_id"], f"Your change to {row['symbol']} came too late for its price.")
        return
    manage.move_levels(trade, stop, target)
    ctx.keep(row, trade, levels)
    ctx.say(row["run_id"], f"You changed the stop loss or target of {row['symbol']}.")


def levels_make_sense(side: Side, price: float, stop: float | None, target: float | None) -> bool:
    """Whether a stop loss is on the losing side of a price and a target on the winning side."""
    sign = 1 if side is Side.BUY else -1
    return (stop is None or (price - stop) * sign > 0) and (
        target is None or (target - price) * sign > 0
    )


def why_close(ctx: Context, row: Row) -> str | None:
    """The reason to close a whole trade that does not depend on its price."""
    if row["state"].get("closing"):
        return str(row["state"]["closing"])
    run = ctx.runs[row["run_id"]]
    if row["close_asked"] or run["status"] != "on":
        return ExitReason.BY_HAND.value
    times = row["config"]["times"]
    if "square_off" in times:
        leftover = row["opened_at"] is not None and row["opened_at"].date() < ctx.at.date()
        if leftover or ctx.minute >= minutes_of(times["square_off"]):
            return ExitReason.SQUARE_OFF.value
    return None


def close_whole(ctx: Context, row: Row, reason: str) -> None:
    """Decide to close a trade, and keep trying until it is closed."""
    if row["state"].get("closing") != reason:
        ctx.mark(row, "closing", reason)
    send_exit(ctx, row, row["held"], reason)


def _no_price_words(row: Mapping[str, Any]) -> str:
    return (
        f"There is no live price for {row['symbol']}, so its stop loss cannot be watched. "
        "Check that your broker is logged in."
    )


def _without_price(ctx: Context, row: Row) -> None:
    """Alert once prices have stayed away. One dropped request says nothing about the broker."""
    since = row["state"].get("no_price_since")
    if since is None:
        ctx.mark(row, "no_price_since", ctx.at.isoformat())
    elif ctx.seconds_since(datetime.fromisoformat(since)) >= TELL_NO_PRICE_AFTER:
        ctx.alert_once(row, _no_price_words(row))


def follow(ctx: Context, row: Row) -> None:
    """Judge one open trade at the latest price."""
    _apply_change(ctx, row)
    seen = ctx.prices.get(judged(row))
    own = ctx.prices.get((row["symbol"], row["exchange"]))
    if own is not None and own.last != row["last_price"]:
        ctx.change(row, last_price=own.last)
    reason = why_close(ctx, row)
    if reason is not None:
        close_whole(ctx, row, reason)
        return
    if seen is None:
        _without_price(ctx, row)
        return
    if row["note"] == _no_price_words(row):
        ctx.change(row, note="")
    trade, levels = ctx.trade(row)
    exits = manage.on_price(trade, seen.last, row["config"]["exits"])
    if not exits:
        ctx.keep(row, trade, levels)
        keep_stop_order(ctx, row)
        return
    if trade.quantity == 0:
        close_whole(ctx, row, exits[-1].reason.value)
        return
    quantity = sum(exit_.quantity for exit_ in exits)
    if send_exit(ctx, row, quantity, ExitReason.PART.value):
        # The rest of the trade is what the order leaves, whatever the plan said.
        trade.quantity = row["held"] - quantity
        ctx.keep(row, trade, levels)
