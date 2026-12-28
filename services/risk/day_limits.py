"""How many trades a day may hold, and what ends it. Pure, no I/O.

The money limits are :func:`evaluate_aggregate` over the whole day; this adds
the ones that count trades. The clock is an argument: minutes since midnight.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

from services.risk.aggregate import evaluate_aggregate
from services.risk.models import AggregateRisk, BreachReason


class DayEnd(StrEnum):
    """Why no more trades open today."""

    LOSS = "loss"
    PROFIT = "profit"
    LOCK = "lock"
    STOPS = "stops"
    LOSSES_IN_ROW = "losses_in_row"
    TRADES = "trades"
    WEEK = "week"
    MONTH = "month"
    TOTAL = "total"


class NotNow(StrEnum):
    """Why this trade may not open, though the day goes on."""

    OPEN = "open"
    SAME_SIDE = "same_side"
    PER_STOCK = "per_stock"
    WAIT = "wait"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class DayLimits:
    """The trader's limits. ``None`` is a limit that is off."""

    loss: float | None = None
    profit: float | None = None
    lock_at: float | None = None
    lock_keep: float | None = None
    lock_behind: float | None = None
    stops: int | None = None
    losses_in_row: int | None = None
    #: Minutes to pause after the losses in a row; ``None`` ends the day.
    pause_minutes: int | None = None
    trades: int | None = None
    open_trades: int | None = None
    per_symbol: int | None = None
    wait_minutes: int | None = None
    wait_any_symbol: bool = True
    #: The most the week may lose, the days before this one included.
    week_loss: float | None = None
    #: The same for the calendar month.
    month_loss: float | None = None
    #: Buys open together, or sells: they lose together when the market turns.
    same_side: int | None = None


@dataclass(frozen=True, slots=True)
class DayState:
    """One day so far. Every change returns a new one."""

    realized: float = 0.0
    trades: int = 0
    open_trades: int = 0
    stops: int = 0
    losses_in_row: int = 0
    by_symbol: Mapping[str, int] = field(default_factory=dict)
    last_stop: Mapping[str, float] = field(default_factory=dict)
    paused_until: float | None = None
    peak: float = 0.0
    trough: float = 0.0
    lock_armed: bool = False
    lock_floor: float | None = None
    ended: DayEnd | None = None
    #: What the earlier days of the week made, after charges.
    week_before: float = 0.0
    #: The same for the month.
    month_before: float = 0.0


_ENDS = {
    BreachReason.COMBINED_STOP: DayEnd.LOSS,
    BreachReason.COMBINED_TARGET: DayEnd.PROFIT,
    BreachReason.LOCK_PROFIT: DayEnd.LOCK,
}


def trade_opened(state: DayState, symbol: str) -> DayState:
    return replace(
        state,
        trades=state.trades + 1,
        open_trades=state.open_trades + 1,
        by_symbol={**state.by_symbol, symbol: state.by_symbol.get(symbol, 0) + 1},
    )


def trade_undone(state: DayState, symbol: str) -> DayState:
    """Take back a trade whose entry order never filled."""
    count = state.by_symbol.get(symbol, 0) - 1
    others = {name: number for name, number in state.by_symbol.items() if name != symbol}
    return replace(
        state,
        trades=max(0, state.trades - 1),
        open_trades=max(0, state.open_trades - 1),
        by_symbol={**others, symbol: count} if count > 0 else others,
    )


def _least(one: float | None, other: float | None) -> float | None:
    return min((value for value in (one, other) if value is not None), default=None)


def _most(one: float | None, other: float | None) -> float | None:
    return max((value for value in (one, other) if value is not None), default=None)


def stricter(started: DayLimits, now: DayLimits) -> DayLimits:
    """A day's limits after a change: a tighter one holds at once, a looser one from the next day.

    A profit lock is several values that only work together, so the day keeps the
    one it started with, or takes the new one when it had none.
    """
    lock = started if started.lock_at is not None else now
    pause = _most(started.pause_minutes, now.pause_minutes)
    if None in (started.pause_minutes, now.pause_minutes):
        # Without a pause, losses in a row end the day, which is the stricter of the two.
        pause = None
    return DayLimits(
        loss=_least(started.loss, now.loss),
        profit=_least(started.profit, now.profit),
        lock_at=lock.lock_at,
        lock_keep=lock.lock_keep,
        lock_behind=lock.lock_behind,
        stops=_whole(_least(started.stops, now.stops)),
        losses_in_row=_whole(_least(started.losses_in_row, now.losses_in_row)),
        pause_minutes=_whole(pause),
        trades=_whole(_least(started.trades, now.trades)),
        open_trades=_whole(_least(started.open_trades, now.open_trades)),
        per_symbol=_whole(_least(started.per_symbol, now.per_symbol)),
        wait_minutes=_whole(_most(started.wait_minutes, now.wait_minutes)),
        wait_any_symbol=started.wait_any_symbol or now.wait_any_symbol,
        week_loss=_least(started.week_loss, now.week_loss),
        month_loss=_least(started.month_loss, now.month_loss),
        same_side=_whole(_least(started.same_side, now.same_side)),
    )


def _whole(value: float | None) -> int | None:
    return None if value is None else int(value)


def trade_closed(
    state: DayState, limits: DayLimits, symbol: str, net: float, by_stop: bool, now: float
) -> DayState:
    """Count a finished trade. ``net`` is after charges; ``by_stop`` an exit that counts as a stop.

    A stop that closes in profit, as a trailing stop can, is not a stop loss hit.
    """
    stopped = by_stop and net < 0
    in_row = state.losses_in_row + 1 if net < 0 else 0
    after = replace(
        state,
        realized=state.realized + net,
        open_trades=max(0, state.open_trades - 1),
        stops=state.stops + (1 if stopped else 0),
        losses_in_row=in_row,
        last_stop={**state.last_stop, symbol: now} if stopped else state.last_stop,
    )
    if limits.stops is not None and after.stops >= limits.stops:
        return replace(after, ended=after.ended or DayEnd.STOPS)
    if limits.losses_in_row is not None and in_row >= limits.losses_in_row:
        if limits.pause_minutes is None:
            return replace(after, ended=after.ended or DayEnd.LOSSES_IN_ROW)
        return replace(after, losses_in_row=0, paused_until=now + limits.pause_minutes)
    return after


def judge_money(state: DayState, limits: DayLimits, unrealized: float) -> DayState:
    """Judge the day's money, open trades included. Sets ``ended`` when a limit is reached."""
    decision = evaluate_aggregate(
        AggregateRisk(
            combined_stoploss=limits.loss,
            combined_target=limits.profit,
            lock_profit_at=limits.lock_at,
            lock_profit_floor=limits.lock_keep,
            lock_trail_step=limits.lock_behind,
            lock_armed=state.lock_armed,
            lock_floor=state.lock_floor,
            peak_pnl=state.peak,
            trough_pnl=state.trough,
        ),
        state.realized,
        unrealized,
    )
    reason = _ENDS[decision.reason] if decision.reason is not None else None
    today = state.realized + unrealized
    for before, most, end in (
        (state.week_before, limits.week_loss, DayEnd.WEEK),
        (state.month_before, limits.month_loss, DayEnd.MONTH),
    ):
        if reason is None and most is not None and before + today <= -most:
            reason = end
    return replace(
        state,
        peak=decision.peak_pnl,
        trough=decision.trough_pnl,
        lock_armed=decision.lock_armed,
        lock_floor=decision.lock_floor,
        ended=state.ended or reason,
    )


def why_not_open(
    state: DayState, limits: DayLimits, symbol: str, now: float, on_side: int = 0
) -> DayEnd | NotNow | None:
    """Why a new trade in ``symbol`` may not open now, or None when it may.

    ``on_side`` is how many trades are open on the side the new one would take.
    """
    if state.ended is not None:
        return state.ended
    if limits.trades is not None and state.trades >= limits.trades:
        return DayEnd.TRADES
    if limits.open_trades is not None and state.open_trades >= limits.open_trades:
        return NotNow.OPEN
    if limits.same_side is not None and on_side >= limits.same_side:
        return NotNow.SAME_SIDE
    if limits.per_symbol is not None and state.by_symbol.get(symbol, 0) >= limits.per_symbol:
        return NotNow.PER_STOCK
    if state.paused_until is not None and now < state.paused_until:
        return NotNow.PAUSED
    if limits.wait_minutes is not None:
        stops = state.last_stop
        last = max(stops.values(), default=None) if limits.wait_any_symbol else stops.get(symbol)
        if last is not None and now < last + limits.wait_minutes:
            return NotNow.WAIT
    return None


__all__ = [
    "DayEnd",
    "DayLimits",
    "DayState",
    "NotNow",
    "judge_money",
    "stricter",
    "trade_closed",
    "trade_opened",
    "trade_undone",
    "why_not_open",
]
