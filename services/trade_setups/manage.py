"""One trade of a setup: its quantity, its levels, and when it closes. No I/O.

The past test and a running setup both manage a trade through this module, so
a test shows what a run would have done. The rules themselves are in
``services/risk``; this only turns a setup's settings into their arguments.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from services.risk import BreachReason, PositionRisk, Side, TrailMode, evaluate_position
from services.risk.adding import after_adding, has_gained
from services.risk.day_limits import DayEnd, DayLimits
from services.risk.trade_exits import stop_to_entry, tighter_stop, time_limit_reached
from services.trade_setups.settings import most_in_one, risk_of

Values = Mapping[str, Any]
#: Charges in rupees for one fill: BUY or SELL, and its value in rupees.
ChargeFor = Callable[[str, float], float]


class ExitReason(StrEnum):
    """Why a trade, or part of it, closed."""

    STOP = "stop"
    TRAILING_STOP = "trailing_stop"
    TARGET = "target"
    PART = "part"
    OPPOSITE = "opposite"
    TIME_LIMIT = "time_limit"
    SQUARE_OFF = "square_off"
    DAY_LIMIT = "day_limit"
    TEST_END = "test_end"
    BY_HAND = "by_hand"
    ELSEWHERE = "elsewhere"
    REVIEW = "review"
    KEPT = "kept"
    DAILY_TREND = "daily_trend"


#: The exits a "stop losses hit" limit counts, when they lose money.
STOP_EXITS = (ExitReason.STOP, ExitReason.TRAILING_STOP)


def hit_stop(reason: str, gross: float) -> bool:
    """Whether an exit counts towards the day's limit of stop losses.

    A trailing stop that ends a trade above its entry has done its work, even when the charges
    are more than what it made. ``gross`` is what the trade made before charges.
    """
    return reason in STOP_EXITS and gross < 0


class NoTrade(StrEnum):
    """Why a signal could not become a trade."""

    NO_STOP = "no_stop"
    TOO_SMALL = "too_small"
    #: Less money than the smallest trade the trader wants, so charges would eat it.
    TOO_LITTLE = "too_little"
    #: Charges would take more of the target than the trader accepts.
    CHARGES = "charges"


@dataclass(frozen=True, slots=True)
class Levels:
    """The indicator values a stop may need at the moment of entry; None when not known."""

    atr: float | None = None
    range_high: float | None = None
    range_low: float | None = None


@dataclass(frozen=True, slots=True)
class Exit:
    quantity: int
    price: float
    reason: ExitReason


@dataclass(frozen=True, slots=True)
class Buys:
    """How a trade was built up: what buying more of it is judged by. The same for a trade sold short."""

    #: The first quantity, and how far from its price the first stop loss was.
    first: int
    distance: float
    #: The price of the latest buy, and the quantity of all of them.
    latest: float
    total: int
    #: What all of it would lose at the stop loss it had after the latest buy, before charges.
    risk: float
    #: How many times more was bought.
    added: int = 0


@dataclass(slots=True)
class Trade:
    """A trade being managed. ``quantity`` is what is still open."""

    symbol: str
    risk: PositionRisk
    quantity: int
    opened_at: float
    #: Partial exits still to come: the price, and how many to close there.
    parts: list[tuple[float, int]] = field(default_factory=list)
    #: None for a trade opened before OpenAlgo could buy more of one.
    buys: Buys | None = None

    @property
    def is_long(self) -> bool:
        return self.risk.is_long

    @property
    def stop(self) -> float | None:
        return self.risk.effective_stop

    def gain_at(self, price: float) -> float:
        """What one share has made at a price; below zero when it has lost."""
        move = price - self.risk.entry_price
        return move if self.is_long else -move


def _sign(side: Side) -> int:
    return 1 if side is Side.BUY else -1


def stop_price(stop: Values, side: Side, price: float, levels: Levels) -> float | None:
    """Where the stop loss goes, or None when it cannot be placed on the losing side."""
    kind = stop["type"]
    if kind == "range":
        level = levels.range_low if side is Side.BUY else levels.range_high
    elif kind == "atr":
        level = None
        if levels.atr is not None and math.isfinite(levels.atr):
            distance = levels.atr * stop["value"]
            most = price * stop.get("most_pct", 0) / 100
            level = price - _sign(side) * (min(distance, most) if most else distance)
    else:
        distance = price * stop["value"] / 100 if kind == "percent" else stop["value"]
        level = price - _sign(side) * distance
    if level is None or not math.isfinite(level) or level <= 0:
        return None
    return level if (price - level) * _sign(side) > 0 else None


def _target_price(target: Values, side: Side, price: float, stop: float) -> float | None:
    if not target["on"]:
        return None
    distance = {
        "percent": price * target["value"] / 100,
        "points": target["value"],
        "multiple": abs(price - stop) * target["value"],
    }[target["type"]]
    level = price + _sign(side) * distance
    return float(level) if level > 0 else None


def quantity_for(quantity: Values, price: float, stop: float, free_money: float) -> int:
    """Whole shares to trade: what the method gives, within one stock's share and the money left."""
    risk = risk_of(quantity)
    if risk is not None:
        wanted = risk / abs(price - stop)
    elif quantity["method"] == "money":
        wanted = quantity["money"] / price
    else:
        wanted = quantity["shares"]
    most = min(most_in_one(quantity), free_money) / price
    # The small addition keeps a quantity that is whole on paper, such as 50, from reading 49.
    return max(0, math.floor(min(wanted, most) + 1e-9))


def _parts(
    partial: Values, side: Side, price: float, quantity: int, lot: int
) -> list[tuple[float, int]]:
    if not partial["on"]:
        return []
    planned = (
        (
            price * (1 + _sign(side) * part["at_pct"] / 100),
            quantity * part["share_pct"] // 100 // lot * lot,
        )
        for part in partial["parts"]
    )
    return [(level, shares) for level, shares in planned if shares > 0]


def _made(  # noqa: PLR0913 - a trade is these facts and the setup
    setup: Values,
    symbol: str,
    side: Side,
    price: float,
    now: float,
    stop: float,
    quantity: int,
    lot: int = 1,
) -> Trade:
    exits = setup["exits"]
    trail = exits["trail"]
    by_price = trail["on"] and trail["type"] in ("smooth", "steps")
    step = trail["step_pct"] if trail["type"] == "steps" else trail["distance_pct"]
    return Trade(
        symbol=symbol,
        risk=PositionRisk(
            identifier=symbol,
            side=side,
            entry_price=price,
            quantity=quantity,
            stop_price=stop,
            initial_stop_price=stop,
            target_price=_target_price(exits["target"], side, price, stop),
            trailing_enabled=by_price,
            trail_trigger=price * trail["start_pct"] / 100,
            trail_step=price * step / 100 if by_price else 0.0,
            trail_mode=TrailMode.STEPPED if trail["type"] == "steps" else TrailMode.CONTINUOUS,
            highest_price=price,
            lowest_price=price,
        ),
        quantity=quantity,
        opened_at=now,
        parts=_parts(exits["partial"], side, price, quantity, lot),
        buys=Buys(quantity, abs(price - stop), price, quantity, abs(price - stop) * quantity),
    )


def open_trade(  # noqa: PLR0913 - a trade is these six facts and the setup
    setup: Values,
    symbol: str,
    side: Side,
    price: float,
    now: float,
    levels: Levels,
    free_money: float,
) -> Trade | NoTrade:
    """The trade a signal becomes at a price, or why it cannot."""
    stop = stop_price(setup["exits"]["stop"], side, price, levels)
    if stop is None:
        return NoTrade.NO_STOP
    quantity = quantity_for(setup["quantity"], price, stop, free_money)
    if quantity < 1:
        return NoTrade.TOO_SMALL
    if quantity * price < setup["quantity"]["least_value"]:
        return NoTrade.TOO_LITTLE
    return _made(setup, symbol, side, price, now, stop, quantity)


def open_lots(  # noqa: PLR0913 - a trade is these facts and the setup
    setup: Values,
    symbol: str,
    side: Side,
    price: float,
    now: float,
    levels: Levels,
    lot: int,
) -> Trade | NoTrade:
    """The trade a signal becomes in whole lots: a fixed number, or as many as the risk allows."""
    stop = stop_price(setup["exits"]["stop"], side, price, levels)
    if stop is None:
        return NoTrade.NO_STOP
    sizing = setup["quantity"]
    lots = sizing["lots"]
    risk = risk_of(sizing)
    if risk is not None:
        lots = math.floor(risk / (abs(price - stop) * lot) + 1e-9)
    if lots < 1:
        return NoTrade.TOO_SMALL
    return _made(setup, symbol, side, price, now, stop, lots * lot, lot)


def charges_share(trade: Trade, charge_for: ChargeFor) -> tuple[float, float]:
    """A trade's charges, and what percentage they are of what it makes at its target.

    Both sides are charged at the entry price: the exit price moves the charges
    by paise, and it is not known. Without a target, the first stop loss
    stands in for it.
    """
    price = trade.risk.entry_price
    value = price * trade.quantity
    paid = charge_for("BUY", value) + charge_for("SELL", value)
    level = trade.risk.target_price
    if level is None:
        level = trade.risk.initial_stop_price
    if level is None:
        return paid, math.inf
    return paid, 100 * paid / (abs(level - price) * trade.quantity)


def worth_its_charges(
    setup: Values, trade: Trade | NoTrade, charge_for: ChargeFor
) -> Trade | NoTrade:
    """The trade, unless its charges are more of its target than the setup accepts."""
    most = setup["quantity"].get("most_charges_pct", 0)
    if isinstance(trade, NoTrade) or not most:
        return trade
    # Rounded, so a trade exactly at the limit is not turned away by a rounding error.
    return NoTrade.CHARGES if round(charges_share(trade, charge_for)[1], 6) > most else trade


def open_kept(
    setup: Values, symbol: str, price: float, now: float, quantity: int
) -> Trade | NoTrade:
    """A trade bought again for delivery: the quantity it had, with the wider stop loss."""
    stop = stop_price(setup["exits"]["stop"], Side.BUY, price, Levels())
    if stop is None:
        return NoTrade.NO_STOP
    if quantity < 1:
        return NoTrade.TOO_SMALL
    return _made(setup, symbol, Side.BUY, price, now, stop, quantity)


def at_fill(  # noqa: PLR0913 - what was planned, what was filled, and the setup
    setup: Values,
    planned: Trade,
    price: float,
    quantity: int,
    now: float,
    levels: Levels,
    lot: int = 1,
) -> Trade:
    """The trade as it was filled: its price and quantity decide its stop, target and parts.

    A stop that cannot be worked out from the fill stays where it was planned,
    because a trade never goes without one.
    """
    side = planned.risk.side
    stop = stop_price(setup["exits"]["stop"], side, price, levels)
    if stop is None:
        stop = planned.stop if planned.stop is not None else price
    return _made(setup, planned.symbol, side, price, now, stop, quantity, lot)


def may_add(trade: Trade, price: float, exits: Values) -> bool:
    """Whether a trade has gained enough at a price to buy more of it.

    Not once part of it has closed, because buying back what was just sold
    only pays charges twice.
    """
    add, buys = exits.get("add"), trade.buys
    if add is None or not add["on"] or buys is None or trade.quantity != buys.total:
        return False
    return buys.added < add["times"] and has_gained(
        trade.risk, buys.latest, price, add["after"] * buys.distance
    )


def shares_to_add(setup: Values, trade: Trade, price: float, free_money: float) -> int:
    """How many more shares to buy: a share of the first quantity, within the money allowed."""
    if trade.buys is None:
        return 0
    sizing = setup["quantity"]
    room = min(most_in_one(sizing) - trade.risk.entry_price * trade.quantity, free_money)
    wanted = trade.buys.first * setup["exits"]["add"]["share_pct"] / 100
    return max(0, math.floor(min(wanted, room / price) + 1e-9))


def lots_to_add(setup: Values, lot: int, price: float, free_money: float) -> int:
    """How many more of an option to buy, or none when the money left does not cover them."""
    quantity = int(setup["exits"]["add"]["lots"]) * lot
    return quantity if quantity * price <= free_money else 0


def add(trade: Trade, price: float, quantity: int) -> None:
    """More of a trade was filled: one average price and one stop loss for all of it."""
    buys = trade.buys
    if buys is None:
        raise ValueError("This trade does not know how it was built up")
    trade.risk = after_adding(
        trade.risk, trade.quantity, price, quantity, buys.distance, buys.first * buys.distance
    )
    trade.quantity += quantity
    lost = 0.0 if trade.stop is None else -trade.gain_at(trade.stop) * trade.quantity
    trade.buys = replace(
        buys, latest=price, total=buys.total + quantity, risk=max(0.0, lost), added=buys.added + 1
    )


def _move_stop_to_entry(trade: Trade, extra: float) -> None:
    entry = trade.risk.entry_price
    level = entry + extra if trade.is_long else entry - extra
    trade.risk = replace(trade.risk, stop_price=tighter_stop(trade.risk, level))


def move_levels(trade: Trade, stop: float | None, target: float | None) -> None:
    """Put a trade's stop loss or target where the trader asked; None leaves one as it is."""
    risk = trade.risk
    if stop is not None:
        risk = replace(risk, stop_price=stop, initial_stop_price=stop)
    if target is not None:
        risk = replace(risk, target_price=target)
    trade.risk = risk


def on_price(trade: Trade, price: float, exits: Values) -> list[Exit]:
    """Judge a trade at a price: move its stop, then say what closes.

    The trade's open quantity is reduced by what is returned, so the caller
    must act on every exit.
    """
    to_entry = exits["to_entry"]
    if to_entry["on"]:
        entry = trade.risk.entry_price
        stop = stop_to_entry(
            trade.risk,
            price,
            after=entry * to_entry["after_pct"] / 100,
            extra=entry * to_entry["extra_pct"] / 100,
        )
        trade.risk = replace(trade.risk, stop_price=stop)
    decision = evaluate_position(trade.risk, price)
    if not decision.evaluated:
        return []
    trade.risk = replace(
        trade.risk,
        stop_price=decision.stop_price,
        highest_price=decision.highest_price,
        lowest_price=decision.lowest_price,
    )
    if decision.breached:
        reason = ExitReason.TARGET
        if decision.reason is BreachReason.STOP:
            moved = decision.stop_price != trade.risk.initial_stop_price
            reason = ExitReason.TRAILING_STOP if moved else ExitReason.STOP
        return [close(trade, price, reason)]
    closed = []
    while trade.parts and trade.gain_at(price) >= abs(trade.parts[0][0] - trade.risk.entry_price):
        _level, shares = trade.parts.pop(0)
        trade.quantity -= shares
        closed.append(Exit(shares, price, ExitReason.PART))
        if exits["partial"]["stop_to_entry"]:
            _move_stop_to_entry(trade, 0.0)
    return closed


def close(trade: Trade, price: float, reason: ExitReason) -> Exit:
    """Close what is left of a trade."""
    quantity, trade.quantity = trade.quantity, 0
    return Exit(quantity, price, reason)


def on_candle(
    trade: Trade, price: float, now: float, turned_against: bool, exits: Values
) -> ExitReason | None:
    """The exits judged when a candle closes: the opposite signal and the time limit."""
    if exits["opposite"]["on"] and turned_against:
        return ExitReason.OPPOSITE
    limit = exits["time_limit"]
    if limit["on"] and time_limit_reached(
        trade.risk,
        price,
        held_minutes=now - trade.opened_at,
        limit_minutes=limit["minutes"],
        gain=trade.risk.entry_price * limit["below_pct"] / 100,
    ):
        return ExitReason.TIME_LIMIT
    return None


def follow_line(trade: Trade, price: float, line: float | None) -> None:
    """Raise the stop to an indicator's line while that line is on the losing side of the price."""
    if line is None or not math.isfinite(line) or trade.gain_at(price) <= trade.gain_at(line):
        return
    trade.risk = replace(trade.risk, stop_price=tighter_stop(trade.risk, line))


def day_limits(limits: Values, capital: float) -> DayLimits:
    """The day's limits as the risk core takes them; one that is off or not there is None."""

    def when_on(group: str, name: str) -> Any:
        return limits[group][name] if group in limits and limits[group]["on"] else None

    def money(group: str) -> float | None:
        """A limit set in rupees or as a share of the capital."""
        if group not in limits or not limits[group].get("on", True):
            return None
        limit = limits[group]
        return float(
            limit["rupees"] if limit["by"] == "rupees" else capital * limit["percent"] / 100
        )

    in_row = limits["losses_in_row"]
    return DayLimits(
        loss=money("loss"),
        profit=money("profit"),
        lock_at=when_on("lock", "reach"),
        lock_keep=when_on("lock", "keep"),
        lock_behind=when_on("lock", "step") or None,
        stops=when_on("stops", "count"),
        losses_in_row=when_on("losses_in_row", "count"),
        pause_minutes=in_row["minutes"] if in_row.get("then") == "pause" else None,
        trades=when_on("trades", "count"),
        open_trades=when_on("open", "count"),
        per_symbol=when_on("per_stock", "count"),
        wait_minutes=when_on("wait", "minutes"),
        wait_any_symbol=limits.get("wait", {}).get("scope", "all") == "all",
        week_loss=money("week"),
        month_loss=money("month"),
        same_side=when_on("same_side", "count"),
    )


def closes_all(limits: Values, ended: DayEnd) -> bool:
    """Whether what ended the day also closes the setup's open trades. A locked profit always does."""
    if ended is DayEnd.LOCK:
        return True
    limit = limits.get(ended.value)
    return isinstance(limit, Mapping) and limit.get("at_limit") == "close"
