"""Turns candles into buy and sell signals for each entry rule. No I/O.

A signal at a candle uses that candle and the ones before it, never a later
one. An indicator without enough candles gives no signal rather than a guess.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from openalgo import ta

from services.trade_setups.settings import CANDLE_MINUTES

Floats = npt.NDArray[np.float64]
Flags = npt.NDArray[np.bool_]
Whole = npt.NDArray[np.int64]
Values = Mapping[str, Any]

MARKET_OPEN = 9 * 60 + 15
_IST_SECONDS = 19_800
_DAY_SECONDS = 86_400


@dataclass(frozen=True, slots=True)
class Candles:
    """One stock's candles in time order. ``day`` counts days, ``minute`` is the start in IST."""

    time: Whole
    open: Floats
    high: Floats
    low: Floats
    close: Floats
    volume: Floats
    minutes: int

    @property
    def day(self) -> Whole:
        return (self.time + _IST_SECONDS) // _DAY_SECONDS

    @property
    def minute(self) -> Whole:
        return (self.time + _IST_SECONDS) % _DAY_SECONDS // 60

    def __len__(self) -> int:
        return len(self.time)


@dataclass(frozen=True, slots=True)
class Signal:
    """What a rule says at each candle's close.

    ``up`` and ``down`` hold while the rule agrees with a buy or a sell;
    ``turns_up`` and ``turns_down`` mark the candle it began to.
    """

    up: Flags
    down: Flags
    turns_up: Flags
    turns_down: Flags


def _began(state: Flags, known: Flags, day: Whole | None = None) -> Flags:
    """The candles where ``state`` became true, counting only from a candle that was judged.

    With ``day``, the candle before must be of the same day.
    """
    before = np.zeros(len(state), dtype=bool)
    before[1:] = known[:-1] & ~state[:-1]
    if day is not None:
        before[1:] &= day[1:] == day[:-1]
    return state & before


def _signal(up: Flags, down: Flags, known: Flags, day: Whole | None = None) -> Signal:
    up, down = up & known, down & known
    return Signal(up, down, _began(up, known, day), _began(down, known, day))


def _settled(line: Any, warm_up: int) -> Floats:
    """An indicator with its unsettled first values blanked: several start from a guess."""
    values = np.array(line, dtype=np.float64)
    values[:warm_up] = np.nan
    return values


def _enough(candles: Candles, needed: int) -> bool:
    return len(candles) > needed + 1


def _silent(candles: Candles) -> Signal:
    nothing = np.zeros(len(candles), dtype=bool)
    return Signal(nothing, nothing, nothing, nothing)


def average(kind: str, close: Floats, length: int) -> Floats:
    """A moving average, blank until it has settled."""
    warm_up = {"dema": 2, "tema": 3, "hma": 2}.get(kind, 1) * length
    if len(close) <= warm_up:
        return np.full(len(close), np.nan)
    return _settled(getattr(ta, kind)(close, length), warm_up)


def supertrend(candles: Candles, length: int, factor: float) -> tuple[Floats, Flags]:
    """The Supertrend line and whether it is up."""
    if not _enough(candles, length):
        return np.full(len(candles), np.nan), np.zeros(len(candles), dtype=bool)
    line, direction = ta.supertrend(candles.high, candles.low, candles.close, length, float(factor))
    return _settled(line, length), np.asarray(direction) == -1


def rsi(close: Floats, length: int) -> Floats:
    return _settled(ta.rsi(close, length), length)


def atr(candles: Candles, length: int) -> Floats:
    if not _enough(candles, length):
        return np.full(len(candles), np.nan)
    return _settled(ta.atr(candles.high, candles.low, candles.close, length), length)


def _per_day(candles: Candles) -> list[slice]:
    edges = np.flatnonzero(np.diff(candles.day)) + 1
    starts = [0, *edges.tolist()] if len(candles) else []
    return [
        slice(start, end) for start, end in zip(starts, [*starts[1:], len(candles)], strict=True)
    ]


def opening_range(candles: Candles, minutes: int) -> tuple[Floats, Floats]:
    """Each day's high and low over its first minutes, blank until they are over.

    A day whose first candle is missing has no range, because its high could be too low.
    """
    high = np.full(len(candles), np.nan)
    low = np.full(len(candles), np.nan)
    minute = candles.minute
    for day in _per_day(candles):
        if minute[day.start] != MARKET_OPEN:
            continue
        first = int(np.searchsorted(minute[day], MARKET_OPEN + minutes))
        high[day][first:] = candles.high[day][:first].max()
        low[day][first:] = candles.low[day][:first].min()
    return high, low


def previous_day(candles: Candles) -> tuple[Floats, Floats, Floats]:
    """The day before's high, low and close, at every candle."""
    high, low, close = (np.full(len(candles), np.nan) for _ in range(3))
    days = _per_day(candles)
    for before, day in zip(days, days[1:], strict=False):
        high[day] = candles.high[before].max()
        low[day] = candles.low[before].min()
        close[day] = candles.close[before][-1]
    return high, low, close


def _beyond(candles: Candles, high: Floats, low: Floats, extra_pct: float) -> Signal:
    """Closes beyond a level. A day's first judged candle already beyond it counts as the breakout."""
    up = candles.close > high * (1 + extra_pct / 100)
    down = candles.close < low * (1 - extra_pct / 100)
    known = ~np.isnan(high)
    day = candles.day
    first = np.zeros(len(candles), dtype=bool)
    first[:1] = True
    first[1:] = ~known[:-1] | (day[1:] != day[:-1])
    signal = _signal(up, down, known, day)
    return Signal(
        signal.up,
        signal.down,
        signal.turns_up | (signal.up & first),
        signal.turns_down | (signal.down & first),
    )


def _opening_range(candles: Candles, values: Values) -> Signal:
    high, low = opening_range(candles, values["minutes"])
    return _beyond(candles, high, low, values["extra_pct"])


def _previous_day(candles: Candles, values: Values) -> Signal:
    high, low, _close = previous_day(candles)
    return _beyond(candles, high, low, values["extra_pct"])


def pivot_range(candles: Candles) -> tuple[Floats, Floats]:
    """The top and bottom of the central pivot range, made from the day before's prices."""
    high, low, close = previous_day(candles)
    middle = (high + low) / 2
    # As far above the pivot as the middle is below it, or the other way round.
    across = 2 * (high + low + close) / 3 - middle
    return np.maximum(middle, across), np.minimum(middle, across)


def _pivot_range(candles: Candles, values: Values) -> Signal:
    return _beyond(candles, *pivot_range(candles), values["extra_pct"])


def _strong_candle(candles: Candles, values: Values) -> Signal:
    room = (candles.high - candles.low) * values["within_pct"] / 100
    up = (candles.close > candles.open) & (candles.close >= candles.high - room)
    down = (candles.close < candles.open) & (candles.close <= candles.low + room)
    return _signal(up, down, np.ones(len(candles), dtype=bool))


def _average_cross(candles: Candles, values: Values) -> Signal:
    fast = average(values["type"], candles.close, values["fast"])
    slow = average(values["type"], candles.close, values["slow"])
    return _signal(fast > slow, fast < slow, ~np.isnan(slow) & ~np.isnan(fast))


def _price_average(candles: Candles, values: Values) -> Signal:
    line = average(values["type"], candles.close, values["length"])
    return _signal(candles.close > line, candles.close < line, ~np.isnan(line))


def _supertrend(candles: Candles, values: Values) -> Signal:
    line, up = supertrend(candles, values["length"], values["factor"])
    return _signal(up, ~up, ~np.isnan(line))


def vwap(candles: Candles) -> Floats:
    """The day's average price so far, weighted by volume."""
    typical = (candles.high + candles.low + candles.close) / 3
    line = np.full(len(candles), np.nan)
    for day in _per_day(candles):
        traded = np.cumsum(candles.volume[day])
        paid = np.cumsum(typical[day] * candles.volume[day])
        line[day] = np.divide(paid, traded, out=np.full(len(traded), np.nan), where=traded > 0)
    return line


def _vwap(candles: Candles, values: Values) -> Signal:
    line = vwap(candles)
    extra = values["extra_pct"] / 100
    up, down = candles.close > line * (1 + extra), candles.close < line * (1 - extra)
    return _signal(up, down, ~np.isnan(line), candles.day)


def _rsi(candles: Candles, values: Values) -> Signal:
    if not _enough(candles, values["length"]):
        return _silent(candles)
    line = rsi(candles.close, values["length"])
    return _signal(line > values["buy"], line < values["sell"], ~np.isnan(line))


def _blank(candles: Candles) -> Floats:
    return np.full(len(candles), np.nan)


def macd(candles: Candles, values: Values) -> tuple[Floats, Floats]:
    """The MACD line and its signal line."""
    warm_up = values["slow"] + values["signal"]
    if not _enough(candles, warm_up):
        return _blank(candles), _blank(candles)
    line, signal, _bars = ta.macd(candles.close, values["fast"], values["slow"], values["signal"])
    return _settled(line, warm_up), _settled(signal, 0)


def _macd(candles: Candles, values: Values) -> Signal:
    line, signal = macd(candles, values)
    return _signal(line > signal, line < signal, ~np.isnan(line) & ~np.isnan(signal))


def adx(candles: Candles, length: int) -> Floats:
    if not _enough(candles, 2 * length):
        return _blank(candles)
    _plus, _minus, line = ta.adx(candles.high, candles.low, candles.close, length)
    return _settled(line, 2 * length)


def _adx(candles: Candles, values: Values) -> Signal:
    line = adx(candles, values["length"])
    strong = line > values["above"]
    return _signal(strong, strong, ~np.isnan(line))


def bollinger(candles: Candles, values: Values) -> tuple[Floats, Floats]:
    """The upper and the lower Bollinger Band."""
    if not _enough(candles, values["length"]):
        return _blank(candles), _blank(candles)
    upper, _middle, lower = ta.bbands(candles.close, values["length"], float(values["width"]))
    return _settled(upper, values["length"] - 1), _settled(lower, values["length"] - 1)


def _bollinger(candles: Candles, values: Values) -> Signal:
    upper, lower = bollinger(candles, values)
    return _signal(candles.close > upper, candles.close < lower, ~np.isnan(upper))


def stochastic(candles: Candles, values: Values) -> tuple[Floats, Floats]:
    """The Stochastic line and its signal line."""
    warm_up = values["length"] + values["smooth"] + values["signal"]
    if not _enough(candles, warm_up):
        return _blank(candles), _blank(candles)
    main, signal = ta.stochastic(
        candles.high,
        candles.low,
        candles.close,
        values["length"],
        values["smooth"],
        values["signal"],
    )
    return _settled(main, warm_up), _settled(signal, 0)


def _stochastic(candles: Candles, values: Values) -> Signal:
    main, signal = stochastic(candles, values)
    known = ~np.isnan(main) & ~np.isnan(signal)
    above = _signal(main > signal, main < signal, known)
    may_buy, may_sell = main < values["buy"], main > values["sell"]
    # The crossing is judged first, so falling back under the level is not one.
    return Signal(
        above.up & may_buy,
        above.down & may_sell,
        above.turns_up & may_buy,
        above.turns_down & may_sell,
    )


def sar(candles: Candles, values: Values) -> tuple[Floats, Floats]:
    """The Parabolic SAR line, and its trend: above zero while it is up."""
    if not _enough(candles, 2):
        return _blank(candles), _blank(candles)
    line, trend = ta.psar(
        candles.high, candles.low, float(values["step"]), float(values["maximum"]), True
    )
    return _settled(line, 1), _settled(trend, 1)


def _sar(candles: Candles, values: Values) -> Signal:
    _line, trend = sar(candles, values)
    return _signal(trend > 0, trend < 0, ~np.isnan(trend))


def donchian(candles: Candles, length: int) -> tuple[Floats, Floats]:
    """The highest and the lowest price of the candles before each one."""
    if not _enough(candles, length):
        return _blank(candles), _blank(candles)
    top, _middle, bottom = ta.donchian(candles.high, candles.low, length)
    # The channel of the candles before this one; its own high would always contain it.
    upper = np.concatenate(([np.nan], np.asarray(top, dtype=np.float64)[:-1]))
    lower = np.concatenate(([np.nan], np.asarray(bottom, dtype=np.float64)[:-1]))
    return upper, lower


def _donchian(candles: Candles, values: Values) -> Signal:
    upper, lower = donchian(candles, values["length"])
    return _signal(candles.close > upper, candles.close < lower, ~np.isnan(upper))


def cci(candles: Candles, length: int) -> Floats:
    if not _enough(candles, length):
        return _blank(candles)
    return _settled(ta.cci(candles.high, candles.low, candles.close, length), length - 1)


def _cci(candles: Candles, values: Values) -> Signal:
    line = cci(candles, values["length"])
    return _signal(line > values["buy"], line < values["sell"], ~np.isnan(line))


def usual_volume(candles: Candles, length: int) -> Floats:
    """The average volume of the candles before each one."""
    if not _enough(candles, length):
        return _blank(candles)
    totals = np.concatenate(([0.0], np.cumsum(candles.volume)))
    usual = np.full(len(candles), np.nan)
    usual[length:] = (totals[length:-1] - totals[: -length - 1]) / length
    return usual


def _volume(candles: Candles, values: Values) -> Signal:
    usual = usual_volume(candles, values["length"])
    known = ~np.isnan(usual) & (usual > 0)
    heavy = candles.volume >= usual * values["times"]
    return _signal(heavy, heavy, known)


_RULES: dict[str, Callable[[Candles, Values], Signal]] = {
    "opening_range": _opening_range,
    "average_cross": _average_cross,
    "price_average": _price_average,
    "supertrend": _supertrend,
    "vwap": _vwap,
    "rsi": _rsi,
    "macd": _macd,
    "adx": _adx,
    "bollinger": _bollinger,
    "stochastic": _stochastic,
    "sar": _sar,
    "donchian": _donchian,
    "cci": _cci,
    "previous_day": _previous_day,
    "pivot_range": _pivot_range,
    "strong_candle": _strong_candle,
    "volume": _volume,
}


def judge(rule: Mapping[str, Any], candles: Candles) -> Signal:
    """What one rule says at every candle."""
    return _RULES[rule["rule"]](candles, rule["values"])


def larger(candles: Candles, minutes: int) -> tuple[Candles, Whole]:
    """The same prices in larger candles, and for each small one the last large one finished by then.

    That index is -1 before any large candle has finished.
    """
    bucket = (candles.minute - MARKET_OPEN) // minutes + candles.day * 1_000
    starts = np.flatnonzero(np.concatenate(([True], bucket[1:] != bucket[:-1])))
    ends = np.concatenate((starts[1:], [len(candles)])) - 1
    grouped = Candles(
        time=candles.time[starts],
        open=candles.open[starts],
        high=np.maximum.reduceat(candles.high, starts),
        low=np.minimum.reduceat(candles.low, starts),
        close=candles.close[ends],
        volume=np.add.reduceat(candles.volume, starts),
        minutes=minutes,
    )
    own = np.searchsorted(starts, np.arange(len(candles)), side="right") - 1
    # Judged by the clock, so a large candle missing its last small one still ends on time.
    ends_at = candles.minute + candles.minutes
    closes_at = MARKET_OPEN + ((candles.minute - MARKET_OPEN) // minutes + 1) * minutes
    return grouped, np.where(ends_at >= closes_at, own, own - 1)


def confirms(rule: Mapping[str, Any], candles: Candles) -> tuple[Flags, Flags]:
    """The candles at which a confirming rule agrees with a buy, and with a sell."""
    size = CANDLE_MINUTES[rule["candle"]]
    if size == candles.minutes:
        signal = judge(rule, candles)
        return signal.up, signal.down
    grouped, finished = larger(candles, size)
    signal = judge(rule, grouped)
    known = finished >= 0
    return signal.up[finished] & known, signal.down[finished] & known


def levels(rule: Mapping[str, Any], candles: Candles) -> tuple[Floats, Floats]:
    """The prices whose crossing in the next candle would start a trade, as known at each close.

    Blank for a rule that has no level of its own.
    """
    values = rule["values"]
    if rule["rule"] == "donchian" and _enough(candles, values["length"]):
        top, _middle, bottom = ta.donchian(candles.high, candles.low, values["length"])
        return np.asarray(top, dtype=np.float64), np.asarray(bottom, dtype=np.float64)
    if rule["rule"] == "previous_day":
        high, low, _close = previous_day(candles)
    elif rule["rule"] == "pivot_range":
        high, low = pivot_range(candles)
    elif rule["rule"] == "opening_range":
        high, low = opening_range(candles, values["minutes"])
        # Known already at the close of the range's last candle.
        ending = candles.minute + candles.minutes == MARKET_OPEN + values["minutes"]
        following = np.flatnonzero(ending[:-1] & (candles.day[1:] == candles.day[:-1]))
        high[following], low[following] = high[following + 1], low[following + 1]
        if len(candles) and ending[-1]:
            today = candles.day == candles.day[-1]
            if candles.minute[today][0] == MARKET_OPEN:
                high[-1], low[-1] = candles.high[today].max(), candles.low[today].min()
    else:
        return np.full(len(candles), np.nan), np.full(len(candles), np.nan)
    extra = values["extra_pct"] / 100
    return high * (1 + extra), low * (1 - extra)


@dataclass(frozen=True, slots=True)
class Entries:
    """Where a setup says buy or sell, and where its entry rules still agree with one."""

    buy: Flags
    sell: Flags
    still_buy: Flags
    still_sell: Flags
    #: The price that opens a buy or a sell as soon as it is crossed, blank where none does.
    cross_buy: Floats
    cross_sell: Floats


def entries(entry: Mapping[str, Any], candles: Candles) -> Entries:
    """What a setup's entry rules say at each candle's close."""
    if not len(candles):
        nothing, blank = np.zeros(0, dtype=bool), np.zeros(0)
        return Entries(nothing, nothing, nothing, nothing, blank, blank)
    trigger = judge(entry["trigger"], candles)
    votes = [confirms(rule, candles) for rule in entry["confirmations"]]
    needed = entry["needed"] or len(votes)
    buy, sell = trigger.turns_up.copy(), trigger.turns_down.copy()
    still_buy, still_sell = trigger.up.copy(), trigger.down.copy()
    if entry.get("when") == "cross":
        above, below = levels(entry["trigger"], candles)
    else:
        above = below = np.full(len(candles), np.nan)
    # One already beyond the level has crossed it, so only a price short of it can still cross.
    may_buy, may_sell = candles.close <= above, candles.close >= below
    if votes:
        enough_up = np.sum([up for up, _down in votes], axis=0) >= needed
        enough_down = np.sum([down for _up, down in votes], axis=0) >= needed
        buy &= enough_up
        sell &= enough_down
        still_buy &= enough_up
        still_sell &= enough_down
        may_buy &= enough_up
        may_sell &= enough_down
    if entry["direction"] == "buy":
        sell[:] = may_sell[:] = False
    elif entry["direction"] == "sell":
        buy[:] = may_buy[:] = False
    cross_buy, cross_sell = np.where(may_buy, above, np.nan), np.where(may_sell, below, np.nan)
    return Entries(buy, sell, still_buy, still_sell, cross_buy, cross_sell)
