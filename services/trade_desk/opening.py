"""Turns a signal into an order, if every check allows it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from database import trade_desk_db as store
from services.risk import Side
from services.risk.day_limits import trade_opened, why_not_open
from services.trade_desk import ai_check, book, contracts, market, orders, settings
from services.trade_desk.closing import never_opened
from services.trade_desk.context import Context, account_of, direction
from services.trade_desk.market import Instrument, Price
from services.trade_desk.chart_facts import facts_of
from services.trade_desk.orders import Order
from services.trade_setups import cost, manage, simulate
from services.trade_setups.manage import Levels, NoTrade, Trade
from utils.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Want:
    """A trade a setup would like to open."""

    run_id: int
    instrument: Instrument
    side: Side
    price: float
    until: Any
    levels: Levels
    why: str = ""
    strength: float = 0.0
    #: What it was refused for while it waits to be tried again.
    waited_for: str = ""
    #: The stop loss, target and quantity the trader chose for a trade placed by hand, else None.
    by_hand: Mapping[str, Any] | None = None
    #: How good the signal looks, from 0 to 100, or None when that is not known.
    score: float | None = None


class Skip(Exception):
    """Why a signal was not traded; the message is written for the trader."""


class NoPrice(Skip):
    """A signal whose price did not come this time. The next pass asks for it again."""


class AskingAI(Skip):
    """A trade the rules allow whose AI check has no answer yet. The next pass looks again."""


class NoRoom(Skip):
    """A signal refused only because of what is open now, so a trade that closes makes room."""


#: The refusals of a day's limits that a trade closing lifts.
_ROOM = frozenset({"open", "same_side"})


NOT_OPENED = {
    "loss": "the day's loss limit was reached.",
    "profit": "the day's profit target was reached.",
    "lock": "the day's profit is locked.",
    "stops": "the day's limit of stop losses was reached.",
    "losses_in_row": "too many trades in a row lost.",
    "trades": "the day's limit of trades was reached.",
    "week": "the week's loss limit was reached.",
    "month": "the month's loss limit was reached.",
    "total": "the loss limit for all strategies was reached.",
    "open": "the most trades you allow are already open.",
    "same_side": "the most trades you allow on the same side are already open.",
    "per_stock": "it was traded as often as you allow today.",
    "wait": "it is too soon after a stop loss.",
    "paused": "trading is paused after losses in a row.",
    "no_stop": "its stop loss would not be on the losing side of the price.",
    "too_small": "your settings allow less than one share or lot.",
    "too_little": "the trade would be smaller than the smallest you allow.",
    "charges": "charges would take more of its target than you accept.",
}


@dataclass(frozen=True, slots=True)
class _Buying:
    """What will be traded, and the price its stop loss is judged on."""

    instrument: Instrument
    price: Price
    action: str
    #: The side and price the trade is managed by.
    side: Side
    judged: float
    lot: int = 1


@dataclass(frozen=True, slots=True)
class Ready:
    """A trade that passed every check, and the order that opens it, still without its quantity."""

    setup: Mapping[str, Any]
    buying: _Buying
    order: Order
    trade: Trade


def sentence(skip: Skip) -> str:
    """A refusal on its own, not after what was refused."""
    words = str(skip)
    return words[:1].upper() + words[1:]


def _allowed_now(ctx: Context, want: Want, setup: Mapping[str, Any]) -> None:
    run = ctx.runs[want.run_id]
    if ctx.at > want.until:
        late = "it waited too long." if want.by_hand is not None else "the signal is too old."
        raise Skip(want.waited_for or late)
    if run["kind"] != "swing" and not simulate.may_enter_at(setup["times"], ctx.minute):
        raise Skip("it is outside your times for new trades.")
    if any(
        (row["signal_symbol"], row["signal_exchange"]) == want.instrument
        for row in ctx.of_run(want.run_id)
    ):
        raise Skip("this strategy already has a trade in it.")
    clock = book.clock(run["kind"], ctx.now)
    on_side = sum(row["side"] == want.side.value for row in ctx.today_of(want.run_id))
    refusal = why_not_open(
        ctx.day(want.run_id), ctx.limits(want.run_id), want.instrument[0], clock, on_side
    )
    if refusal is not None:
        kind = NoRoom if refusal.value in _ROOM else Skip
        raise kind(NOT_OPENED[refusal.value])
    section = ctx.section(want.run_id)
    if len(ctx.of_section(want.run_id)) >= section.most_open:
        raise NoRoom(f"the most open {section.name} trades allowed is {section.most_open}.")


def spread_allows(entry: Mapping[str, Any], price: Price) -> None:
    if not entry["spread_pct"]:
        return
    if price.spread_pct is None:
        raise Skip("your broker sent no buyer and seller prices to check.")
    if price.spread_pct > entry["spread_pct"]:
        raise Skip(f"buyers and sellers are {price.spread_pct:.2f}% apart.")


def _choose(ctx: Context, want: Want, setup: Mapping[str, Any]) -> _Buying:
    """What to buy or sell for a signal, at its live price."""
    seen = ctx.prices.get(want.instrument)
    if seen is None:
        raise NoPrice("no live price came for it.")
    signal = simulate.Signal(want.side, want.price, 0)
    if simulate.ran_past(setup["entry"], signal, seen.last):
        raise Skip("the price had already run too far.")
    if ctx.runs[want.run_id]["kind"] != "option":
        return _Buying(want.instrument, seen, want.side.value, want.side, seen.last)
    try:
        chosen = contracts.pick(setup["option"], want.side, seen.last, ctx.now, ctx.api_key)
    except contracts.NoContract as error:
        raise Skip(str(error)) from error
    on_index = setup["option"]["judge_by"] == "index"
    return _Buying(
        (chosen.symbol, chosen.exchange),
        chosen.price,
        "BUY",
        want.side if on_index else Side.BUY,
        seen.last if on_index else chosen.price.last,
        chosen.lot,
    )


def with_override(setup: Mapping[str, Any], own: Mapping[str, Any] | None) -> dict[str, Any]:
    """The setup a trade uses, with the stock's own stop loss, target and quantity for the day."""
    used = deepcopy(dict(setup))
    if not own:
        return used
    if own.get("stop_pct") is not None:
        used["exits"]["stop"] = {
            **used["exits"]["stop"],
            "type": "percent",
            "value": own["stop_pct"],
        }
    if own.get("target_pct") is not None:
        used["exits"]["target"] = {
            **used["exits"]["target"],
            "on": True,
            "type": "percent",
            "value": own["target_pct"],
        }
    if own.get("quantity") is not None:
        used["quantity"] = {**used["quantity"], "method": "fixed", "shares": own["quantity"]}
    return used


def _used(rows: Iterable[Mapping[str, Any]]) -> float:
    return sum(
        (row["entry_price"] or row["last_price"] or 0) * (row["held"] or row["quantity"])
        for row in rows
    )


def free_money(ctx: Context, run_id: int, setup: Mapping[str, Any]) -> tuple[float, bool]:
    """What a buy may use, and whether the section's money is what limits it."""
    own = float(setup["quantity"]["capital"]) - _used(ctx.of_run(run_id))
    shared = ctx.section(run_id).money - _used(ctx.of_section(run_id))
    return min(own, shared), shared < own


def _plan(
    ctx: Context, want: Want, setup: Mapping[str, Any], buying: _Buying, price: float
) -> Trade:
    clock = book.clock(ctx.runs[want.run_id]["kind"], ctx.now)
    free, by_section = free_money(ctx, want.run_id, setup)
    name = ctx.section(want.run_id).name
    symbol = want.instrument[0]
    if "option" not in setup:
        trade = manage.open_trade(setup, symbol, buying.side, price, clock, want.levels, free)
    else:
        trade = manage.open_lots(
            setup, symbol, buying.side, buying.judged, clock, want.levels, buying.lot
        )
    if setup["quantity"].get("most_charges_pct"):
        trade = manage.worth_its_charges(setup, trade, cost.charges(ctx.runs[want.run_id]["kind"]))
    if trade is NoTrade.TOO_SMALL and by_section and free < price:
        raise NoRoom(f"the money for {name} trades is in use.")
    if trade is NoTrade.TOO_LITTLE and free < setup["quantity"]["least_value"]:
        raise NoRoom("the money left is less than the smallest trade you allow.")
    if isinstance(trade, NoTrade):
        raise Skip(NOT_OPENED[trade.value])
    if "option" in setup and price * trade.quantity > free:
        whose = f"{name} trades" if by_section else "this strategy"
        raise NoRoom(f"the lots cost more than the money left for {whose}.")
    return trade


def _entry_order(
    ctx: Context, want: Want, entry: Mapping[str, Any], buying: _Buying
) -> tuple[Order, float]:
    """The entry order without its quantity, and the most it can pay."""
    if entry["order"] == "market":
        return Order("entry", buying.action, 0), buying.price.last
    # An option's own price at the signal is not known, so its limit starts from the price now.
    from_price = buying.price.last if buying.lot > 1 else want.price
    side = Side.BUY if buying.action == "BUY" else Side.SELL
    limit = simulate.limit_price(entry, simulate.Signal(side, from_price, 0))
    step, _lot = market.contract(buying.instrument)
    price = market.to_step(limit, step, up=buying.action == "SELL")
    cancel_at = ctx.at + timedelta(minutes=entry["cancel_minutes"])
    return Order("entry", buying.action, 0, "", "LIMIT", price, cancel_at=cancel_at), price


def _not_against_another(ctx: Context, want: Want, buying: _Buying) -> None:
    mode = ctx.runs[want.run_id]["mode"]
    for row in ctx.trades:
        if (row["symbol"], row["exchange"], row["mode"]) == (*buying.instrument, mode) and (
            direction(row) != (1 if buying.action == "BUY" else -1)
        ):
            raise Skip("another strategy holds the other side of it.")


def _not_held_already(ctx: Context, want: Want) -> None:
    """Leave out a stock the account holds for delivery, if the trader chose that."""
    run = ctx.runs[want.run_id]
    if not ctx.config["skip_held"] or run["kind"] == "option":
        return
    account = account_of(run, ctx.api_key)
    held = market.net_held(account.mode, "CNC", ctx.api_key, account.binding)
    if held is None:
        raise Skip("your broker did not say which stocks you already hold.")
    if held[want.instrument]:
        raise Skip("you already hold it.")


def place(ctx: Context, values: Mapping[str, Any], state: Mapping[str, Any], order: Order) -> None:
    """Save a new trade with its run's counts for the day, then send the order that opens it."""
    run = ctx.runs[values["run_id"]]
    trade_id = store.add_trade(values, state)
    run["state"] = state
    row = store.get_trade(ctx.user_id, trade_id)
    if row is None:
        raise RuntimeError(f"Trade {trade_id} was not saved")
    ctx.trades.append(row)
    sent = orders.send(row, order, account_of(run, ctx.api_key), ctx.at)
    if sent.unknown:
        ctx.change(row, status="check")
        ctx.alert_once(
            row,
            f"Your broker did not answer the order for {row['symbol']}. OpenAlgo is checking "
            "whether it went through. Check your broker's positions too.",
        )
    elif not sent.ok:
        never_opened(ctx, row, sent.problem)
        ctx.alert(run["id"], f"The order for {row['symbol']} was refused: {sent.problem}")


def _product(kind: str) -> str:
    return "CNC" if kind == "swing" else "MIS"


def ready(ctx: Context, want: Want) -> Ready:
    """The trade a signal, or the trader, asks for, once every check allows it. Sends nothing.

    Raises:
        Skip: When a check refuses it.
    """
    run, setup = ctx.runs[want.run_id], ctx.setups[want.run_id]
    _allowed_now(ctx, want, setup)
    own = store.get_overrides(ctx.user_id, ctx.at.date()).get(want.instrument[0])
    setup = with_override(setup, own if run["kind"] != "option" else None)
    setup = with_override(setup, want.by_hand)
    buying = _choose(ctx, want, setup)
    spread_allows(setup["entry"], buying.price)
    _not_against_another(ctx, want, buying)
    _not_held_already(ctx, want)
    blank, price = _entry_order(ctx, want, setup["entry"], buying)
    trade = _plan(ctx, want, setup, buying, price)
    chosen = (want.by_hand or {}).get("quantity")
    if chosen is not None and trade.quantity != chosen:
        # The trader confirmed a number, so another one is never sent in its place.
        raise Skip(f"your money and limits allow {trade.quantity} shares now, not {chosen}.")
    return Ready(setup, buying, blank, trade)


def _half(ctx: Context, want: Want, found: Ready) -> Ready:
    """The same trade at half its size, checked again by the rules."""
    lot, setup = found.buying.lot, deepcopy(dict(found.setup))
    units = found.trade.quantity // lot // 2
    if units < 1:
        raise Skip("the AI check asked for a smaller trade, and this is already the smallest.")
    if "option" in setup:
        setup["quantity"].update(method="fixed", lots=units)
    else:
        setup["quantity"].update(method="fixed", shares=units)
    price = found.order.price or found.buying.price.last
    return replace(found, setup=setup, trade=_plan(ctx, want, setup, found.buying, price))


def _checked(ctx: Context, want: Want, found: Ready) -> tuple[Ready, str]:
    """The trade as the AI check leaves it, the same or smaller, and what was said about it.

    The rules have just allowed it at the price of this pass, also when the answer comes later.
    """
    run, trade, action = ctx.runs[want.run_id], found.trade, found.buying.action
    about = (want.run_id, want.instrument, want.side, want.price, want.until)
    try:
        opinion = ai_check.ask(
            about, lambda: facts_of(ctx, want, found), settings.opinions_needed(ctx.config)
        )
    except ai_check.NoAnswer:
        opinion = ai_check.Opinion("none", "", "")
    if opinion is None:
        raise AskingAI("the AI check did not answer in time.")
    store.add_opinion(
        {
            "user_id": ctx.user_id,
            "run_id": run["id"],
            "mode": run["mode"],
            "at": ctx.at,
            "symbol": found.buying.instrument[0],
            "exchange": found.buying.instrument[1],
            "action": action,
            "price": found.buying.price.last,
            "stop": trade.stop,
            "target": trade.risk.target_price,
            "quantity": trade.quantity,
            "answer": opinion.answer,
            "reason": opinion.reason,
            "model": opinion.by[:200],
        }
    )
    if opinion.answer == "none":
        raise Skip(ai_check.UNANSWERED)
    said = f"{opinion.reason} ({opinion.by})"
    if opinion.answer == ai_check.SKIP:
        raise Skip(f"the AI check was against it: {said}")
    smaller = opinion.answer == ai_check.SMALLER
    words = "asked for half the size" if smaller else "agreed"
    ctx.say(run["id"], f"AI check {words} for {found.buying.instrument[0]}: {said}")
    return (_half(ctx, want, found) if smaller else found), said


def _open(ctx: Context, want: Want) -> None:
    run, found = ctx.runs[want.run_id], ready(ctx, want)
    # The trader saw the AI's opinion on an order placed by hand, and decided.
    opinion = ""
    if ctx.config["ai_check"] and want.by_hand is None:
        found, opinion = _checked(ctx, want, found)
    setup, buying, trade = found.setup, found.buying, found.trade
    state = book.state_to_dict(trade_opened(ctx.day(want.run_id), want.instrument[0]))
    values = {
        "run_id": run["id"],
        "user_id": ctx.user_id,
        "mode": run["mode"],
        "symbol": buying.instrument[0],
        "exchange": buying.instrument[1],
        "product": _product(run["kind"]),
        "action": buying.action,
        "signal_symbol": want.instrument[0],
        "signal_exchange": want.instrument[1],
        "side": want.side.value,
        "config": setup,
        "status": "opening",
        "quantity": trade.quantity,
        "held": 0,
        "last_price": buying.price.last,
        "state": {
            **book.trade_to_dict(trade, want.levels),
            "why": want.why,
            "score": want.score,
            "ai": opinion,
        },
        "created_at": ctx.at,
    }
    order = replace(found.order, quantity=trade.quantity)
    place(ctx, values, state, order)


def _refused_by_hand(ctx: Context, want: Want, why: str) -> None:
    """Say on the page, as a problem, that an order the trader confirmed was not placed."""
    side = "buy" if want.side is Side.BUY else "sell"
    words = f"Your {side} order for {want.instrument[0]} was not placed: {why}"
    store.add_event(
        ctx.user_id, want.run_id if want.run_id in ctx.runs else None, "problem", words, ctx.at
    )


def take(ctx: Context, want: Want) -> Want | None:
    """Open the trade a signal asks for, or say why not.

    Returns the signal when it should be tried again: a trade that is closing now will make
    room for it, as in a past test, which closes that trade first, its price did not come, or the
    AI check has not answered yet.
    """
    run = ctx.runs.get(want.run_id)
    if run is None or run["status"] != "on" or want.run_id not in ctx.setups:
        if want.by_hand is not None:
            _refused_by_hand(ctx, want, "that strategy is no longer running.")
        return None
    try:
        _open(ctx, want)
    except Skip as skip:
        if want.by_hand is not None:
            _refused_by_hand(ctx, want, str(skip))
            return None
        makes_room = isinstance(skip, NoRoom) and any(
            row["state"].get("closing") for row in ctx.of_section(want.run_id)
        )
        if makes_room or isinstance(skip, (NoPrice, AskingAI)):
            return replace(want, waited_for=str(skip))
        side = "Buy" if want.side is Side.BUY else "Sell"
        ctx.say(run["id"], f"{side} signal in {want.instrument[0]} not traded: {skip}")
    return None
