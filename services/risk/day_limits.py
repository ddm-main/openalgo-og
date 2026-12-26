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


class NotNow(StrEnum):
    """Why this trade may not open, though the day goes on."""

    OPEN = "open"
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


def trade_closed(
    state: DayState, limits: DayLimits, symbol: str, net: float, by_stop: bool, now: float
) -> DayState:
    """Count a finished trade. ``net`` is after charges; ``by_stop`` any exit at the stop loss.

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
    return replace(
        state,
        peak=decision.peak_pnl,
        trough=decision.trough_pnl,
        lock_armed=decision.lock_armed,
        lock_floor=decision.lock_floor,
        ended=state.ended or reason,
    )


def why_not_open(
    state: DayState, limits: DayLimits, symbol: str, now: float
) -> DayEnd | NotNow | None:
    """Why a new trade in ``symbol`` may not open now, or None when it may."""
    if state.ended is not None:
        return state.ended
    if limits.trades is not None and state.trades >= limits.trades:
        return DayEnd.TRADES
    if limits.open_trades is not None and state.open_trades >= limits.open_trades:
        return NotNow.OPEN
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
    "trade_closed",
    "trade_opened",
    "why_not_open",
]
