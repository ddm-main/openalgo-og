"""A stock's candles with every signal and level a setup's walk needs. No I/O."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, fields
from typing import Any

import numpy as np

from services.risk import Side
from services.trade_setups import reasons, rules, score
from services.trade_setups.rules import Candles, Flags, Floats
from services.trade_setups.settings import CANDLE_MINUTES

#: A running setup reads candles this often, or every minute when it trades on smaller ones.
READ_MINUTES = 5


@dataclass(frozen=True, slots=True)
class Prepared:
    """A stock's candles with every signal and level the walk needs, one value per candle."""

    candles: Candles
    buy: Flags
    sell: Flags
    against_buy: Flags
    against_sell: Flags
    #: Where the entry rules still agree with an open buy, and with an open sell.
    still_buy: Flags
    still_sell: Flags
    #: The level whose crossing opens a trade from the next candle on, blank where none does.
    cross_buy: Floats
    cross_sell: Floats
    atr: Floats
    range_high: Floats
    range_low: Floats
    line: Floats
    last_close: Floats
    #: How many times its usual volume the signal candle traded.
    busy: Floats
    #: How good a buy, and a sell, looks at each candle, from 0 to 100.
    score_buy: Floats
    score_sell: Floats
    #: Where a running setup would have read the candles.
    read: Flags
    at: Mapping[int, int]
    #: Which of the setup's own candles was the newest finished one, counted from the first.
    finished: Floats
    #: Why each signal came, by its candle.
    why: Mapping[int, str] = field(default_factory=dict)
    #: Why a trade opened at a crossing after a candle would, by that candle and its side.
    why_cross: Mapping[tuple[int, Side], str] = field(default_factory=dict)

    def scores_at(self, index: int) -> tuple[float, float]:
        """The score of a buy and of a sell at a candle, blank when they are not known."""
        return float(self.score_buy[index]), float(self.score_sell[index])


def first_strength(entry: Mapping[str, Any], stock: Prepared, index: int, side: Side) -> float:
    """How strongly a signal asks to be taken before others that came with it. Zero is unranked."""
    first = entry.get("first", "list")
    if first == "volume":
        value = float(stock.busy[index])
    elif first == "move":
        value = abs(float(stock.candles.close[index] / stock.last_close[index]) - 1)
    elif first == "score":
        value = stock.scores_at(index)[0 if side is Side.BUY else 1]
    else:
        return 0.0
    return 0.0 if np.isnan(value) else value


def _expand(values: Any, finished: Any) -> Any:
    """A larger candle's values at each small candle, blank before the first is finished."""
    spread = np.asarray(values)[finished]
    if spread.dtype == np.bool_:
        return spread & (finished >= 0)
    return np.where(finished >= 0, spread, np.nan)


def _trail_line(trail: Mapping[str, Any], candles: Candles) -> Floats:
    if trail["on"] and trail["type"] == "supertrend":
        return rules.supertrend(candles, trail["length"], trail["factor"])[0]
    if trail["on"] and trail["type"] == "average":
        return rules.average(trail["average"], candles.close, trail["length"])
    return np.full(len(candles), np.nan)


def prepare(setup: Mapping[str, Any], base: Candles) -> Prepared:
    """Work out every signal of a setup on one stock.

    ``base`` may hold smaller candles than the setup trades on: signals then
    come from the larger ones, and exits are still judged on the small ones.
    """
    size = CANDLE_MINUTES[setup["entry"]["candle"]]
    if size == base.minutes:
        candles, finished = base, np.arange(len(base))
    else:
        candles, finished = rules.larger(base, size)
    just_closed = np.diff(finished, prepend=-1) > 0
    exits = setup["exits"]
    says = rules.entries(setup["entry"], candles)
    against = rules.judge(exits["opposite"], candles)
    stop = exits["stop"]
    atr = (
        rules.atr(candles, stop["atr_length"])
        if stop["type"] == "atr"
        else np.full(len(candles), np.nan)
    )
    busy = reasons.usual_volume_times(candles)
    score_buy, score_sell = score.scores(candles, busy)
    trigger = setup["entry"]["trigger"]
    if trigger["rule"] == "opening_range":
        high, low = rules.opening_range(candles, trigger["values"]["minutes"])
    else:
        high = low = np.full(len(candles), np.nan)
    return Prepared(
        candles=base,
        buy=_expand(says.buy, finished) & just_closed,
        sell=_expand(says.sell, finished) & just_closed,
        against_buy=_expand(against.turns_down, finished) & just_closed,
        against_sell=_expand(against.turns_up, finished) & just_closed,
        still_buy=_expand(says.still_buy, finished) & just_closed,
        still_sell=_expand(says.still_sell, finished) & just_closed,
        cross_buy=_expand(says.cross_buy, finished),
        cross_sell=_expand(says.cross_sell, finished),
        atr=_expand(atr, finished),
        range_high=_expand(high, finished),
        range_low=_expand(low, finished),
        line=_expand(_trail_line(exits["trail"], candles), finished),
        last_close=rules.previous_day(base)[2],
        busy=_expand(busy, finished),
        score_buy=_expand(score_buy, finished),
        score_sell=_expand(score_sell, finished),
        read=(base.minute + base.minutes - rules.MARKET_OPEN) % min(READ_MINUTES, size) == 0,
        at=places(base),
        finished=np.asarray(finished, dtype=np.float64),
    )


def places(candles: Candles) -> dict[int, int]:
    return {int(moment): index for index, moment in enumerate(candles.time)}


def crosses(stock: Prepared, base: Candles, index: int) -> tuple[Side, float] | None:
    """The level a candle's price crosses, if the candle before it left one short of being crossed."""
    before = index - 1
    if before < 0 or base.day[before] != base.day[index]:
        return None
    last = base.close[before]
    if last <= stock.cross_buy[before] < base.high[index]:
        return Side.BUY, float(stock.cross_buy[before])
    if last >= stock.cross_sell[before] > base.low[index]:
        return Side.SELL, float(stock.cross_sell[before])
    return None


def _crossings(whole: Prepared, base: Candles, kept: Any) -> list[tuple[int, Side]]:
    """The candles after which a level is crossed, among those kept, each with its side."""
    if np.isnan(whole.cross_buy).all() and np.isnan(whole.cross_sell).all():
        return []
    found = []
    for index in kept:
        crossed = crosses(whole, base, int(index))
        if crossed is not None:
            found.append((int(index) - 1, crossed[0]))
    return found


def for_days(setup: Mapping[str, Any], base: Candles, days: Collection[int] | None) -> Prepared:
    """A stock prepared for a walk: only the days it is watched, with each signal's reason.

    The days before them settle the indicators and are then let go, so that a
    long test of many stocks fits in memory. ``None`` keeps every day.
    """
    whole = prepare(setup, base)
    kept = np.arange(len(base)) if days is None else np.flatnonzero(np.isin(base.day, list(days)))
    signals = [
        (int(index), Side.BUY if whole.buy[index] else Side.SELL)
        for index in kept[whole.buy[kept] | whole.sell[kept]]
    ]
    words = reasons.reasons_for(setup["entry"], base, signals)
    crossings = _crossings(whole, base, kept)
    said = {
        side: reasons.reasons_for(setup["entry"], base, found, {index for index, _side in found})
        for side in (Side.BUY, Side.SELL)
        if (found := [(index, way) for index, way in crossings if way is side])
    }
    candles = Candles(
        minutes=base.minutes,
        **{
            part.name: getattr(base, part.name)[kept]
            for part in fields(base)
            if part.name != "minutes"
        },
    )
    arrays = {
        part.name: getattr(whole, part.name)[kept]
        for part in fields(whole)
        if part.name not in ("candles", "at", "why", "why_cross")
    }
    place = {int(index): new for new, index in enumerate(kept)}
    return Prepared(
        candles=candles,
        at=places(candles),
        why={place[index]: text for index, text in words.items()},
        why_cross={
            (place[index], side): text
            for side, texts in said.items()
            for index, text in texts.items()
        },
        **arrays,
    )


def just_listed(entry: Mapping[str, Any], since: int, minute: float) -> bool:
    """Whether a candle is the first to close after a stock joined the list, when the setup asks.

    ``since`` is the minute it joined. A stock watched from the opening has
    missed no signal, so nothing about it is late.
    """
    if not entry.get("late") or since <= rules.MARKET_OPEN:
        return False
    return minute - CANDLE_MINUTES[entry["candle"]] <= since < minute


def agreed_side(stock: Prepared, index: int) -> Side | None:
    """The side the entry rules agree with at a candle's close, whenever that began."""
    if stock.still_buy[index]:
        return Side.BUY
    return Side.SELL if stock.still_sell[index] else None


def again_side(
    entry: Mapping[str, Any], stopped: tuple[Side | None, int] | None, stock: Prepared, index: int
) -> Side | None:
    """The side to enter again after a stop loss, when the setup allows it and its rules still agree.

    ``stopped`` is the side of the last stop loss today and how many there were.
    """
    if stopped is None or not 0 < stopped[1] <= entry.get("again", 0):
        return None
    side = stopped[0]
    if side is Side.BUY and stock.still_buy[index]:
        return Side.BUY
    return Side.SELL if side is Side.SELL and stock.still_sell[index] else None
