"""What a setup sees on a stock's chart: its lines, its signals, and what it waits for. No I/O."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from services.risk import Side
from services.trade_setups import reasons, rules
from services.trade_setups.prepared import Prepared, crosses, prepare
from services.trade_setups.rules import Candles, Floats
from services.trade_setups.settings import CANDLE_MINUTES, RULES

Values = Mapping[str, Any]

#: How far from the last price the next signal's price is looked for, in percent.
_REACH_PCT = 5.0
#: How exactly it is found, as a share of the price.
_NEAR = 0.0001


@dataclass(frozen=True, slots=True)
class Line:
    """One line of an indicator. ``pane`` is "price", or the rule whose numbers it shares."""

    label: str
    values: Floats
    pane: str = "price"


def _average_label(values: Values, length: str) -> str:
    return f"{values['type'].upper()} {values[length]}"


def _pair(names: tuple[str, str], lines: tuple[Floats, Floats], pane: str = "price") -> list[Line]:
    return [Line(name, values, pane) for name, values in zip(names, lines, strict=True)]


#: The lines each rule judges by, from the same functions the signals use.
_LINES: dict[str, Callable[[Candles, Values], list[Line]]] = {
    "average_cross": lambda c, v: [
        Line(_average_label(v, name), rules.average(v["type"], c.close, v[name]))
        for name in ("fast", "slow")
    ],
    "price_average": lambda c, v: [
        Line(_average_label(v, "length"), rules.average(v["type"], c.close, v["length"]))
    ],
    "supertrend": lambda c, v: [
        Line(
            f"Supertrend {v['length']}, {v['factor']:g}",
            rules.supertrend(c, v["length"], v["factor"])[0],
        )
    ],
    "vwap": lambda c, _v: [Line("VWAP", rules.vwap(c))],
    "opening_range": lambda c, v: _pair(
        (f"High of first {v['minutes']} minutes", f"Low of first {v['minutes']} minutes"),
        rules.opening_range(c, v["minutes"]),
    ),
    "previous_day": lambda c, _v: _pair(
        ("High of the day before", "Low of the day before"), rules.previous_day(c)[:2]
    ),
    "pivot_range": lambda c, _v: _pair(
        ("Pivot range top", "Pivot range bottom"), rules.pivot_range(c)
    ),
    "bollinger": lambda c, v: _pair(
        ("Upper Bollinger Band", "Lower Bollinger Band"), rules.bollinger(c, v)
    ),
    "donchian": lambda c, v: _pair(
        (f"Highest of {v['length']} candles", f"Lowest of {v['length']} candles"),
        rules.donchian(c, v["length"]),
    ),
    "sar": lambda c, v: [Line("Parabolic SAR", rules.sar(c, v)[0])],
    "rsi": lambda c, v: [
        Line(
            "RSI",
            rules.rsi(c.close, v["length"])
            if len(c) > v["length"] + 1
            else np.full(len(c), np.nan),
            "rsi",
        )
    ],
    "macd": lambda c, v: _pair(("MACD", "MACD signal"), rules.macd(c, v), "macd"),
    "adx": lambda c, v: [Line("ADX", rules.adx(c, v["length"]), "adx")],
    "stochastic": lambda c, v: _pair(
        ("Stochastic", "Stochastic signal"), rules.stochastic(c, v), "stochastic"
    ),
    "cci": lambda c, v: [Line("CCI", rules.cci(c, v["length"]), "cci")],
    "volume": lambda c, v: [
        Line(
            "Times the usual volume",
            np.divide(
                c.volume,
                usual := rules.usual_volume(c, v["length"]),
                out=np.full(len(c), np.nan),
                where=usual > 0,
            ),
            "volume",
        )
    ],
    "strong_candle": lambda _c, _v: [],
}


def lines_of(rule: Mapping[str, Any], candles: Candles) -> list[Line]:
    """A rule's lines at each candle, those of a larger candle once it has closed."""
    size = CANDLE_MINUTES[rule["candle"]] if "candle" in rule else candles.minutes
    if size == candles.minutes:
        return _LINES[rule["rule"]](candles, rule["values"])
    grouped, finished = rules.larger(candles, size)
    return [
        replace(line, values=np.where(finished >= 0, line.values[finished], np.nan))
        for line in _LINES[rule["rule"]](grouped, rule["values"])
    ]


def _rules_of(setup: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    entry, exits = setup["entry"], setup["exits"]
    opposite = [exits["opposite"]] if exits["opposite"]["on"] else []
    return [entry["trigger"], *entry["confirmations"], *opposite]


def lines(setup: Mapping[str, Any], candles: Candles, prepared: Prepared) -> list[Line]:
    """Every line the setup decides by, each once, and the one its stop loss follows."""
    found: dict[str, Line] = {}
    for rule in _rules_of(setup):
        for line in lines_of(rule, candles):
            found.setdefault(line.label, line)
    drawn = [line.values for line in found.values()]
    if not np.isnan(prepared.line).all() and not any(
        np.array_equal(values, prepared.line, equal_nan=True) for values in drawn
    ):
        found["Trailing stop line"] = Line("Trailing stop line", prepared.line)
    return list(found.values())


def _number(value: float) -> str:
    return "not known yet" if np.isnan(value) else f"{value:,.2f}"


def conditions(entry: Mapping[str, Any], candles: Candles) -> list[dict[str, Any]]:
    """Each entry rule at the last candle: what a buy and a sell need, and whether they have it."""
    found = []
    for place, rule in enumerate((entry["trigger"], *entry["confirmations"])):
        starts = place == 0
        if starts:
            signal = rules.judge(rule, candles)
            up, down = signal.up, signal.down
        else:
            up, down = rules.confirms(rule, candles)
        buy, sell = reasons.needs(rule)
        found.append(
            {
                "label": RULES[rule["rule"]].label,
                "starts": starts,
                "now": ", ".join(
                    f"{line.label} {_number(float(line.values[-1]))}"
                    for line in lines_of(rule, candles)
                ),
                "buy": {"needs": buy, "met": bool(up[-1])},
                "sell": {"needs": sell, "met": bool(down[-1])},
            }
        )
    return found


def _with_close(candles: Candles, price: float) -> Candles:
    """The candles with one more that opens at the last price and closes at ``price``."""
    last = float(candles.close[-1])
    more = {
        "time": int(candles.time[-1]) + candles.minutes * 60,
        "open": last,
        "high": max(last, price),
        "low": min(last, price),
        "close": price,
        "volume": float(candles.volume[-1]),
    }
    return Candles(
        minutes=candles.minutes,
        **{name: np.append(getattr(candles, name), value) for name, value in more.items()},
    )


def next_price(trigger: Mapping[str, Any], candles: Candles, side: Side) -> float | None:
    """The price the next candle must close beyond for the first rule to signal a side.

    None when no price within reach would, such as while the rule already agrees.
    """
    last = float(candles.close[-1])
    way = 1 if side is Side.BUY else -1

    def turns(price: float) -> bool:
        signal = rules.judge(trigger, _with_close(candles, price))
        return bool((signal.turns_up if side is Side.BUY else signal.turns_down)[-1])

    yes, no = last * (1 + way * _REACH_PCT / 100), last * (1 - way * _REACH_PCT / 100)
    if not turns(yes) or turns(no):
        return None
    while abs(yes - no) > last * _NEAR:
        middle = (yes + no) / 2
        if turns(middle):
            yes = middle
        else:
            no = middle
    return round(yes, 2)


@dataclass(frozen=True, slots=True)
class Seen:
    """A signal: the candle it came at, its side and price, and why."""

    index: int
    side: Side
    price: float
    why: str
    #: Whether the price crossed a level after that candle, not at its close.
    crossed: bool = False


def signals(setup: Mapping[str, Any], prepared: Prepared, first: int) -> list[Seen]:
    """Every signal from a candle on, in order."""
    entry, candles = setup["entry"], prepared.candles
    closed = [
        (index, Side.BUY if prepared.buy[index] else Side.SELL)
        for index in range(first, len(candles))
        if prepared.buy[index] or prepared.sell[index]
    ]
    words = reasons.reasons_for(entry, candles, closed)
    found = [Seen(index, side, float(candles.close[index]), words[index]) for index, side in closed]
    for index in range(max(first, 1), len(candles)):
        crossed = crosses(prepared, candles, index)
        if crossed is None:
            continue
        side, level = crossed
        why = reasons.why(entry, candles, index - 1, side, crossed=True)
        found.append(Seen(index, side, level, why, crossed=True))
    return sorted(found, key=lambda each: each.index)


__all__ = ["Line", "Seen", "conditions", "lines", "next_price", "prepare", "signals"]
