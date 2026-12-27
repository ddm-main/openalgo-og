"""Every setting of a trade setup: its label, its limits and its starting value.

The page draws its form from ``describe()`` and the server checks every save
with ``parse_setup``, so a setting is defined here and nowhere else. No I/O.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

Values = Mapping[str, Any]


class SetupError(ValueError):
    """A setting the trader has to correct; the message is written for them."""


@dataclass(frozen=True, slots=True)
class Setting:
    """One value a trader can change."""

    label: str
    kind: Literal["number", "choice", "switch", "time", "symbols"]
    default: Any
    minimum: float = 0
    maximum: float = 0
    whole: bool = False
    unit: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    #: Shown only while another setting of the group holds one of these values.
    when: tuple[str, tuple[Any, ...]] | None = None


@dataclass(frozen=True, slots=True)
class Group:
    """Settings that belong together, such as one exit."""

    label: str
    detail: str
    fields: Mapping[str, Setting]


def _number(label: str, default: float, low: float, high: float, unit: str = "") -> Setting:
    return Setting(label, "number", default, low, high, unit=unit)


def _count(label: str, default: int, low: int, high: int, unit: str = "") -> Setting:
    return Setting(label, "number", default, low, high, whole=True, unit=unit)


def _choice(label: str, default: str, *choices: tuple[str, str]) -> Setting:
    return Setting(label, "choice", default, choices=choices)


def _switch(label: str, default: bool = False) -> Setting:
    return Setting(label, "switch", default)


def _time(label: str, default: str) -> Setting:
    return Setting(label, "time", default)


def _when(setting: Setting, field: str, *values: Any) -> Setting:
    return replace(setting, when=(field, values))


CANDLES = (
    ("1m", "1 minute"),
    ("3m", "3 minutes"),
    ("5m", "5 minutes"),
    ("10m", "10 minutes"),
    ("15m", "15 minutes"),
    ("30m", "30 minutes"),
    ("1h", "60 minutes"),
)
CANDLE_MINUTES = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "10m": 10,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    # A whole trading day.
    "1d": 375,
}

_AVERAGES = (
    ("ema", "EMA"),
    ("sma", "SMA"),
    ("wma", "WMA"),
    ("hma", "HMA"),
    ("dema", "DEMA"),
    ("tema", "TEMA"),
)


@dataclass(frozen=True, slots=True)
class Rule:
    """An entry rule: what it does, its values, and whether it can start a trade."""

    label: str
    detail: str
    fields: Mapping[str, Setting]
    trigger: bool = True


RULES: dict[str, Rule] = {
    "opening_range": Rule(
        "Opening range breakout",
        "Price closes beyond the high or low of the first minutes of the day.",
        {
            "minutes": _count("First", 15, 5, 120, "minutes"),
            "extra_pct": _number("Beyond it by", 0, 0, 5, "%"),
        },
    ),
    "average_cross": Rule(
        "Moving average crossover",
        "The fast average crosses the slow one.",
        {
            "type": _choice("Average", "ema", *_AVERAGES),
            "fast": _count("Fast length", 10, 2, 400),
            "slow": _count("Slow length", 50, 3, 500),
        },
    ),
    "price_average": Rule(
        "Price and moving average",
        "Price crosses its average.",
        {
            "type": _choice("Average", "ema", *_AVERAGES),
            "length": _count("Length", 20, 2, 500),
        },
    ),
    "supertrend": Rule(
        "Supertrend",
        "Supertrend turns up or down.",
        {
            "length": _count("Length", 10, 1, 200),
            "factor": _number("Factor", 2, 0.1, 20),
        },
    ),
    "vwap": Rule(
        "VWAP",
        "Price crosses the day's volume-weighted average price.",
        {"extra_pct": _number("Beyond it by", 0, 0, 5, "%")},
    ),
    "rsi": Rule(
        "RSI",
        "RSI rises past the buy level or falls past the sell level.",
        {
            "length": _count("Length", 14, 2, 200),
            "buy": _number("Buy above", 60, 1, 99),
            "sell": _number("Sell below", 40, 1, 99),
        },
    ),
    "macd": Rule(
        "MACD",
        "MACD crosses its signal line.",
        {
            "fast": _count("Fast length", 12, 2, 200),
            "slow": _count("Slow length", 26, 3, 400),
            "signal": _count("Signal length", 9, 1, 200),
        },
    ),
    "adx": Rule(
        "ADX",
        "The trend is strong enough, in either direction.",
        {
            "length": _count("Length", 14, 2, 200),
            "above": _number("Above", 20, 1, 99),
        },
        trigger=False,
    ),
    "bollinger": Rule(
        "Bollinger Bands",
        "Price closes beyond the upper or lower band.",
        {
            "length": _count("Length", 20, 2, 400),
            "width": _number("Width", 2, 0.1, 10),
        },
    ),
    "stochastic": Rule(
        "Stochastic",
        "The main line crosses its signal line, short of the level where it is overdone.",
        {
            "length": _count("Length", 14, 2, 200),
            "smooth": _count("Smoothing", 3, 1, 50),
            "signal": _count("Signal length", 3, 1, 50),
            "buy": _number("Buy only below", 80, 1, 99),
            "sell": _number("Sell only above", 20, 1, 99),
        },
    ),
    "sar": Rule(
        "Parabolic SAR",
        "Parabolic SAR turns up or down.",
        {
            "step": _number("Step", 0.02, 0.001, 1),
            "maximum": _number("Maximum", 0.2, 0.01, 1),
        },
    ),
    "donchian": Rule(
        "Donchian channel",
        "Price closes beyond the highest or lowest price of the candles before it.",
        {"length": _count("Candles", 20, 2, 400)},
    ),
    "cci": Rule(
        "CCI",
        "CCI rises past the buy level or falls past the sell level.",
        {
            "length": _count("Length", 20, 2, 200),
            "buy": _number("Buy above", 100, -500, 500),
            "sell": _number("Sell below", -100, -500, 500),
        },
    ),
    "previous_day": Rule(
        "Previous day's high and low",
        "Price closes beyond yesterday's high or low.",
        {"extra_pct": _number("Beyond it by", 0, 0, 5, "%")},
    ),
    "volume": Rule(
        "Volume",
        "The candle traded more than the ones before it, in either direction.",
        {
            "times": _number("At least", 1.5, 0.1, 50, "x the average"),
            "length": _count("Average of", 20, 2, 200, "candles"),
        },
        trigger=False,
    ),
}

MOST_CONFIRMATIONS = 5
MOST_SYMBOLS = 50
MOST_PARTIAL_EXITS = 3

ENTRY: dict[str, Setting] = {
    "candle": _choice("Candle size", "5m", *CANDLES),
    "direction": _choice(
        "Trade", "both", ("both", "Buy and sell"), ("buy", "Buy only"), ("sell", "Sell only")
    ),
    "needed": _count("Confirmations needed (0 means all)", 0, 0, MOST_CONFIRMATIONS),
    "most_run_pct": _number(
        "Skip a stock already up or down more than (0 means no limit)", 0, 0, 100, "%"
    ),
    "with_nifty": _switch("Buy only when NIFTY is up on the day, sell only when it is down"),
    "order": _choice(
        "Order",
        "market",
        ("market", "Market"),
        ("limit", "Limit"),
    ),
    "limit_pct": _when(
        _number("At most this far beyond the signal price", 0.1, 0, 10, "%"), "order", "limit"
    ),
    "cancel_minutes": _when(
        _count("Cancel if not filled in", 2, 1, 60, "minutes"), "order", "limit"
    ),
    "most_late_pct": _number(
        "Skip when the price has already run past the signal by (0 means no limit)",
        1,
        0,
        100,
        "%",
    ),
    "spread_pct": _number(
        "Skip when the gap between buyers and sellers is above (0 means no limit)",
        0.2,
        0,
        100,
        "%",
    ),
    "first": _choice(
        "When several stocks signal together, take first",
        "volume",
        ("volume", "The one trading the most above its usual volume"),
        ("move", "The one that has moved the most today"),
        ("list", "The one that is first on the list"),
    ),
    "most_stocks": _count("Stocks watched at once, the first on the list", 30, 1, 50),
    "stocks": _choice(
        "Stocks",
        "filters",
        ("filters", "The day's list from my filters"),
        ("chosen", "Stocks I choose"),
    ),
    "symbols": _when(Setting("Names", "symbols", ""), "stocks", "chosen"),
}

EXITS: dict[str, Group] = {
    "stop": Group(
        "Stop loss",
        "Always on. Closes the trade at the most you accept to lose.",
        {
            "type": _choice(
                "Set by",
                "percent",
                ("percent", "Percent"),
                ("points", "Rupees from the entry price"),
                ("atr", "ATR"),
                ("range", "Other side of the opening range"),
            ),
            "value": _when(
                _number("Distance", 1, 0.01, 100_000), "type", "percent", "points", "atr"
            ),
            "atr_length": _when(_count("ATR length", 14, 2, 200), "type", "atr"),
        },
    ),
    "target": Group(
        "Target",
        "Closes the trade at a profit you choose.",
        {
            "on": _switch("On", True),
            "type": _choice(
                "Set by",
                "percent",
                ("percent", "Percent"),
                ("points", "Rupees from the entry price"),
                ("multiple", "Times the stop loss distance"),
            ),
            "value": _number("Distance", 2, 0.01, 100_000),
        },
    ),
    "trail": Group(
        "Trailing stop",
        "Moves the stop loss behind the price as the trade gains. It never moves back.",
        {
            "on": _switch("On", True),
            "type": _choice(
                "Follow",
                "smooth",
                ("smooth", "The best price, smoothly"),
                ("steps", "The best price, in steps"),
                ("supertrend", "Supertrend"),
                ("average", "A moving average"),
            ),
            "start_pct": _when(
                _number("Start after a gain of", 1, 0.01, 100, "%"), "type", "smooth", "steps"
            ),
            "distance_pct": _when(_number("Stay behind by", 0.5, 0.01, 100, "%"), "type", "smooth"),
            "step_pct": _when(
                _number("For each such gain, move up by", 0.5, 0.01, 100, "%"), "type", "steps"
            ),
            "length": _when(_count("Length", 10, 1, 500), "type", "supertrend", "average"),
            "factor": _when(_number("Factor", 2, 0.1, 20), "type", "supertrend"),
            "average": _when(_choice("Average", "ema", *_AVERAGES), "type", "average"),
        },
    ),
    "to_entry": Group(
        "Move stop to entry price",
        "After a gain you choose, the trade can no longer end in a loss of its own.",
        {
            "on": _switch("On"),
            "after_pct": _number("After a gain of", 1, 0.01, 100, "%"),
            "extra_pct": _number("Beyond the entry price by", 0.1, 0, 10, "%"),
        },
    ),
    "time_limit": Group(
        "Time limit",
        "Closes a trade that is not getting anywhere.",
        {
            "on": _switch("On"),
            "minutes": _count("After", 60, 1, 375, "minutes"),
            "below_pct": _number("When the gain is below", 0.3, -100, 100, "%"),
        },
    ),
    "add": Group(
        "Buy more in a winning trade",
        "Buys more once the trade has gained and the entry rules still agree. The stop loss "
        "moves up each time, so all of it together never risks more than the first buy did, "
        "and all of it closes together. The money must fit the most allowed in one stock.",
        {
            "on": _switch("On"),
            "times": _count("At most", 2, 1, 10, "times"),
            "share_pct": _number("Buy each time", 50, 1, 100, "% of the first quantity"),
            "after": _number("After a gain of", 1, 0.25, 100, "times the first stop loss distance"),
        },
    ),
    "exchange_stop": Group(
        "Stop order at the exchange",
        "A second stop loss that works even if OpenAlgo or the internet stops. Past tests do "
        "not use it.",
        {
            "on": _switch("On", True),
            "beyond_pct": _number("Place it beyond the stop loss by", 0.2, 0, 20, "%"),
        },
    ),
}

LIMITS: dict[str, Group] = {
    "loss": Group(
        "Loss for the day",
        "Always on.",
        {
            "by": _choice("Set by", "rupees", ("rupees", "Rupees"), ("percent", "% of capital")),
            "rupees": _when(
                _number("Stop after losing", 1500, 1, 100_000_000, "rupees"), "by", "rupees"
            ),
            "percent": _when(
                _number("Stop after losing", 1.5, 0.01, 100, "% of capital"), "by", "percent"
            ),
        },
    ),
    "week": Group(
        "Loss for the week",
        "No new trades until next Monday once the week has lost this much.",
        {"on": _switch("On"), "rupees": _number("Stop after losing", 5000, 1, 1e8, "rupees")},
    ),
    "stops": Group(
        "Stop losses hit in the day",
        "A trailing stop that closes at a loss counts. One that closes in profit does not.",
        {"on": _switch("On", True), "count": _count("Stop after", 3, 1, 100, "stop losses")},
    ),
    "losses_in_row": Group(
        "Losing trades in a row",
        "A trade that ends below zero after charges.",
        {
            "on": _switch("On", True),
            "count": _count("After", 2, 1, 100, "losing trades"),
            "then": _choice(
                "Then", "stop", ("stop", "Stop for the day"), ("pause", "Pause new trades")
            ),
            "minutes": _when(_count("Pause for", 30, 1, 375, "minutes"), "then", "pause"),
        },
    ),
    "trades": Group(
        "Trades in the day",
        "",
        {"on": _switch("On", True), "count": _count("At most", 5, 1, 500, "trades")},
    ),
    "open": Group(
        "Open at the same time",
        "",
        {"on": _switch("On", True), "count": _count("At most", 3, 1, 100, "trades")},
    ),
    "per_stock": Group(
        "Trades in the same stock",
        "",
        {"on": _switch("On", True), "count": _count("At most", 1, 1, 50, "a day")},
    ),
    "wait": Group(
        "Wait after a stop loss",
        "",
        {
            "on": _switch("On", True),
            "minutes": _count("Wait", 15, 1, 375, "minutes"),
            "scope": _choice("Before trading", "all", ("all", "Any stock"), ("same", "That stock")),
        },
    ),
    "profit": Group(
        "Profit for the day",
        "",
        {
            "on": _switch("On"),
            "rupees": _number("Stop after making", 3000, 1, 100_000_000, "rupees"),
        },
    ),
    "lock": Group(
        "Lock a profit",
        "Once the day's profit reaches an amount, closes everything if it falls back.",
        {
            "on": _switch("On"),
            "reach": _number("After making", 2000, 1, 100_000_000, "rupees"),
            "keep": _number("Keep", 1000, 0, 100_000_000, "rupees"),
            "step": _number(
                "Then stay behind the best profit by (0 means off)", 0, 0, 100_000_000, "rupees"
            ),
        },
    ),
}

#: What happens to open trades when a limit ends the day.
AT_LIMIT = _choice(
    "When a limit ends the day",
    "keep",
    ("keep", "Keep open trades with their stop loss"),
    ("close", "Close open trades at once"),
)

QUANTITY: dict[str, Setting] = {
    "capital": _number("Capital for this setup", 100_000, 1_000, 1_000_000_000, "rupees"),
    "method": _choice(
        "Quantity from",
        "risk",
        ("risk", "The most you accept to lose on a trade"),
        ("fixed", "A fixed number of shares"),
        ("money", "A fixed amount of money"),
    ),
    "risk": _when(
        _number("Most to lose on a trade", 500, 1, 100_000_000, "rupees"), "method", "risk"
    ),
    "shares": _when(_count("Shares", 1, 1, 1_000_000), "method", "fixed"),
    "money": _when(
        _number("Money for each trade", 20_000, 1, 1_000_000_000, "rupees"), "method", "money"
    ),
    "most_in_one_pct": _number("Most money in one stock", 20, 0.1, 100, "% of capital"),
}

TIMES: dict[str, Setting] = {
    "first_entry": _time("First entry", "09:30"),
    "last_entry": _time("Last entry", "14:30"),
    "pause": _switch("Pause new trades in the middle of the day"),
    "pause_from": _when(_time("From", "12:00"), "pause", True),
    "pause_to": _when(_time("To", "13:00"), "pause", True),
    "square_off": _time("Close every trade at", "15:10"),
    **{
        day: _switch(f"Trade on {name}", True)
        for day, name in (
            ("mon", "Monday"),
            ("tue", "Tuesday"),
            ("wed", "Wednesday"),
            ("thu", "Thursday"),
            ("fri", "Friday"),
        )
    },
}

#: Which contract an option setup buys: a call on a buy signal, a put on a sell signal.
OPTION: dict[str, Setting] = {
    "index": _choice(
        "Index",
        "NIFTY",
        ("NIFTY", "NIFTY"),
        ("BANKNIFTY", "BANKNIFTY"),
        ("FINNIFTY", "FINNIFTY"),
        ("MIDCPNIFTY", "MIDCPNIFTY"),
        ("SENSEX", "SENSEX"),
    ),
    "expiry": _choice(
        "Expiry",
        "nearest",
        ("nearest", "The nearest"),
        ("next", "The one after it"),
        ("month", "The last of the month"),
    ),
    "strike": _choice(
        "Strike by",
        "distance",
        ("distance", "Distance from the index"),
        ("premium", "Option price"),
    ),
    "steps": _when(
        _count("Strikes out of the money (0 is at the money, below 0 is in the money)", 0, -20, 20),
        "strike",
        "distance",
    ),
    "premium": _when(_number("Nearest to", 150, 1, 100_000, "rupees"), "strike", "premium"),
    "premium_min": _number("Lowest option price (0 means no limit)", 0, 0, 100_000, "rupees"),
    "premium_max": _number("Highest option price (0 means no limit)", 0, 0, 100_000, "rupees"),
    "min_volume": _count("Least contracts traded today (0 means no limit)", 0, 0, 10**9),
    "min_oi": _count("Least open interest (0 means no limit)", 0, 0, 10**9),
    "judge_by": _choice(
        "Stop loss and target on", "option", ("option", "The option price"), ("index", "The index")
    ),
    "flip": _switch("After an opposite signal closes a trade, open one the other way"),
    "last_entry_expiry": _time("Last entry on expiry day", "13:00"),
}


@dataclass(frozen=True, slots=True)
class Form:
    """The settings one kind of setup has."""

    entry: Mapping[str, Setting]
    exits: Mapping[str, Group]
    limits: Mapping[str, Group]
    quantity: Mapping[str, Setting]
    times: Mapping[str, Setting]
    option: Mapping[str, Setting] | None = None
    #: Rules that need more than one candle a day.
    without_rules: frozenset[str] = frozenset()


def _with(group: Group, **fields: Setting) -> Group:
    return replace(group, fields={**group.fields, **fields})


def _without(fields: Mapping[str, Any], *names: str) -> dict[str, Any]:
    return {name: value for name, value in fields.items() if name not in names}


def _option_form() -> Form:
    trail, to_entry = EXITS["trail"].fields, EXITS["to_entry"].fields
    exits = {
        **EXITS,
        "stop": _with(
            EXITS["stop"],
            type=_choice(
                "Set by", "percent", ("percent", "Percent"), ("points", "Points from the entry")
            ),
            value=replace(EXITS["stop"].fields["value"], default=20),
        ),
        "target": _with(
            EXITS["target"], value=replace(EXITS["target"].fields["value"], default=40)
        ),
        "trail": _with(
            EXITS["trail"],
            type=_choice(
                "Follow",
                "smooth",
                ("smooth", "The best price, smoothly"),
                ("steps", "The best price, in steps"),
            ),
            start_pct=replace(trail["start_pct"], default=20),
            distance_pct=replace(trail["distance_pct"], default=10),
            step_pct=replace(trail["step_pct"], default=10),
        ),
        "to_entry": _with(EXITS["to_entry"], after_pct=replace(to_entry["after_pct"], default=20)),
        "add": Group(
            EXITS["add"].label,
            "Buys more of the same option once the trade has gained and the entry rules still "
            "agree on the index. The stop loss moves up each time, so all of it together never "
            "risks more than the first buy did, and all of it closes together.",
            {
                "on": EXITS["add"].fields["on"],
                "times": EXITS["add"].fields["times"],
                "lots": _count("Buy each time", 1, 1, 1000, "lots"),
                "after": EXITS["add"].fields["after"],
            },
        ),
        "exchange_stop": _with(
            EXITS["exchange_stop"],
            beyond_pct=replace(EXITS["exchange_stop"].fields["beyond_pct"], default=5, maximum=50),
        ),
    }
    limits = {
        **LIMITS,
        "open_loss": Group(
            "Loss on open options",
            "Closes every open option once together they are losing this much.",
            {
                "on": _switch("On"),
                "by": _choice(
                    "Set by", "rupees", ("rupees", "Rupees"), ("percent", "% of what they cost")
                ),
                "rupees": _when(
                    _number("Close after losing", 1000, 1, 1e8, "rupees"), "by", "rupees"
                ),
                "percent": _when(
                    _number("Close after losing", 25, 0.1, 100, "% of what they cost"),
                    "by",
                    "percent",
                ),
            },
        ),
    }
    quantity = {
        "capital": QUANTITY["capital"],
        "method": _choice(
            "Quantity from",
            "fixed",
            ("fixed", "A fixed number of lots"),
            ("risk", "The most you accept to lose on a trade"),
        ),
        "lots": _when(_count("Lots for each trade", 1, 1, 1000, "lots"), "method", "fixed"),
        "risk": QUANTITY["risk"],
    }
    entry = _without(ENTRY, "with_nifty", "first", "most_stocks", "stocks", "symbols")
    entry["spread_pct"] = replace(entry["spread_pct"], default=1)
    entry["most_late_pct"] = replace(entry["most_late_pct"], default=0.3)
    entry["most_run_pct"] = replace(
        entry["most_run_pct"],
        label="Skip when the index is already up or down more than (0 means no limit)",
    )
    return Form(entry, exits, limits, quantity, TIMES, OPTION)


def _swing_form() -> Form:
    entry = {
        **ENTRY,
        "candle": _choice("Candle size", "1d", ("1d", "1 day")),
        "direction": _choice("Trade", "buy", ("buy", "Buy only")),
        "stocks": replace(ENTRY["stocks"], default="chosen"),
    }
    exits = {
        **EXITS,
        "stop": _with(
            EXITS["stop"],
            type=_choice(
                "Set by",
                "percent",
                ("percent", "Percent"),
                ("points", "Rupees from the entry price"),
                ("atr", "ATR"),
            ),
            value=replace(EXITS["stop"].fields["value"], default=5),
        ),
        "target": _with(
            EXITS["target"], value=replace(EXITS["target"].fields["value"], default=10)
        ),
        "trail": _with(
            EXITS["trail"],
            start_pct=replace(EXITS["trail"].fields["start_pct"], default=5),
            distance_pct=replace(EXITS["trail"].fields["distance_pct"], default=3),
            step_pct=replace(EXITS["trail"].fields["step_pct"], default=3),
        ),
        "time_limit": _with(
            EXITS["time_limit"],
            minutes=_count("After", 15, 1, 365, "days"),
            below_pct=replace(EXITS["time_limit"].fields["below_pct"], default=2),
        ),
    }
    limits = _without(LIMITS, "wait", "lock", "profit")
    limits["losses_in_row"] = Group(
        "Losing trades in a row",
        "Counted over the trades closed on one day.",
        {"on": _switch("On", True), "count": _count("Stop for the day after", 2, 1, 100)},
    )
    times = {"first_entry": _time("Review and enter at", "09:20")}
    return Form(
        entry, exits, limits, QUANTITY, times, without_rules=frozenset({"opening_range", "vwap"})
    )


#: Only an intraday stock trade can be kept: options always close the same day.
KEEP = Group(
    "Keep a winning trade for swing",
    "Near the end of the day, a buy that has made at least what it first risked, in a stock "
    "whose daily Supertrend is up, is sold and bought again for delivery. It then follows these "
    "values and closes when the daily Supertrend turns down. A price can jump past a stop loss "
    "overnight.",
    {
        "on": _switch("On"),
        "at": _time("Decide at", "15:00"),
        "most": _count("Keep at most", 2, 1, 50, "trades"),
        "stop_pct": _number("Stop loss", 5, 0.1, 50, "%"),
        "target_pct": _number("Target (0 means none)", 10, 0, 1000, "%"),
        "trail_after_pct": _number("Trail after a gain of", 5, 0.01, 100, "%"),
        "trail_pct": _number("Trail behind by (0 means off)", 3, 0, 50, "%"),
        "days": _count("Close after (0 means no limit)", 15, 0, 365, "days"),
    },
)

Kind = Literal["stock", "option", "swing"]
FORMS: dict[str, Form] = {
    "stock": Form(ENTRY, {**EXITS, "keep": KEEP}, LIMITS, QUANTITY, TIMES),
    "option": _option_form(),
    "swing": _swing_form(),
}

_HHMM = re.compile(r"\A([01]\d|2[0-3]):([0-5]\d)\Z")
_EARLIEST = "09:15"
_LATEST = "15:25"
_NAME_LENGTH = 60


def minutes_of(hhmm: str) -> int:
    """Minutes since midnight for a checked ``HH:MM``."""
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _check_number(value: Any, label: str, setting: Setting) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SetupError(f"{label} needs a number.")
    if setting.whole and not isinstance(value, int):
        raise SetupError(f"{label} needs a whole number.")
    if not setting.minimum <= value <= setting.maximum:
        raise SetupError(f"{label} must be between {setting.minimum:,g} and {setting.maximum:,g}.")
    return value


def split_symbols(text: str) -> list[str]:
    """The stocks named in a checked list, each once."""
    return list(dict.fromkeys(re.split(r"[\s,]+", text.upper().strip()))) if text.strip() else []


def _check_symbols(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 2000:
        raise SetupError(f"{label} needs stock names such as RELIANCE, SBIN.")
    names = split_symbols(value)
    wrong = [name for name in names if not re.fullmatch(r"[A-Z0-9&_-]{1,30}", name)]
    if wrong:
        raise SetupError(f"{label}: {wrong[0][:30]} is not a stock name.")
    if len(names) > MOST_SYMBOLS:
        raise SetupError(f"{label}: choose at most {MOST_SYMBOLS} stocks.")
    return ", ".join(names)


def _check(value: Any, label: str, setting: Setting) -> Any:
    if setting.kind == "symbols":
        return _check_symbols(value, label)
    if setting.kind == "number":
        return _check_number(value, label, setting)
    if setting.kind == "switch":
        if not isinstance(value, bool):
            raise SetupError(f"{label} must be on or off.")
        return value
    if setting.kind == "choice":
        if not isinstance(value, str) or value not in dict(setting.choices):
            words = ", ".join(name for _value, name in setting.choices)
            raise SetupError(f"{label} must be one of: {words}.")
        return value
    return _check_time(value, label)


def _check_time(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _HHMM.match(value):
        raise SetupError(f"{label} needs a time such as 09:30.")
    if not _EARLIEST <= value <= _LATEST:
        raise SetupError(f"{label} must be between {_EARLIEST} and {_LATEST}.")
    return value


def _values(raw: Any, fields: Mapping[str, Setting], title: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != set(fields):
        raise SetupError(f"The {title} settings are incomplete. Reload the page.")
    return {
        name: _check(raw[name], f"{title}: {setting.label}", setting)
        for name, setting in fields.items()
    }


def _groups(raw: Any, groups: Mapping[str, Group], title: str) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict) or set(raw) != set(groups):
        raise SetupError(f"The {title} settings are incomplete. Reload the page.")
    return {key: _values(raw[key], group.fields, group.label) for key, group in groups.items()}


def _refuse_crossed(key: str, values: Values) -> None:
    """The pairs of values that only make sense one way round."""
    label = RULES[key].label
    if "fast" in values and values["fast"] >= values["slow"]:
        raise SetupError(f"{label}: the fast length must be shorter than the slow length.")
    if key in ("rsi", "cci") and values["buy"] < values["sell"]:
        raise SetupError(f"{label}: the buy level must not be below the sell level.")
    if key == "sar" and values["step"] > values["maximum"]:
        raise SetupError(f"{label}: the step must not be above the maximum.")


def _rule(raw: Any, role: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"rule", "values"}:
        raise SetupError(f"The {role} is incomplete. Reload the page.")
    key = raw["rule"]
    if not isinstance(key, str) or key not in RULES:
        raise SetupError(f"Choose a rule for the {role}.")
    values = _values(raw["values"], RULES[key].fields, RULES[key].label)
    _refuse_crossed(key, values)
    return {"rule": key, "values": values}


def _confirmations(raw: Any, candle: str, form: Form) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise SetupError("The confirmations are incomplete. Reload the page.")
    if len(raw) > MOST_CONFIRMATIONS:
        raise SetupError(f"Use at most {MOST_CONFIRMATIONS} confirmations.")
    checked = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"rule", "values", "candle"}:
            raise SetupError("A confirmation is incomplete. Reload the page.")
        rule = _rule({"rule": item["rule"], "values": item["values"]}, "confirmation")
        size = _check(item["candle"], "Confirmation candle size", form.entry["candle"])
        if CANDLE_MINUTES[size] < CANDLE_MINUTES[candle] or (
            CANDLE_MINUTES[size] % CANDLE_MINUTES[candle]
        ):
            raise SetupError(
                "A confirmation's candle size must be the same as the trigger's or a multiple "
                "of it, such as 15 minutes with 5."
            )
        checked.append({**rule, "candle": size})
    return checked


def _opposite(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"on", "rule", "values"}:
        raise SetupError("The opposite signal exit is incomplete. Reload the page.")
    if not isinstance(raw["on"], bool):
        raise SetupError("The opposite signal exit must be on or off.")
    rule = _rule({"rule": raw["rule"], "values": raw["values"]}, "opposite signal exit")
    if not RULES[rule["rule"]].trigger:
        raise SetupError(
            f"{RULES[rule['rule']].label} has no direction, so it cannot be the opposite signal."
        )
    return {"on": raw["on"], **rule}


_PARTIAL_FIELDS = {
    "at_pct": _number("Gain", 1, 0.01, 100, "%"),
    "share_pct": _count("Part to sell", 50, 1, 99, "%"),
}


def _partial(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"on", "parts", "stop_to_entry"}:
        raise SetupError("The partial exit settings are incomplete. Reload the page.")
    if not isinstance(raw["on"], bool) or not isinstance(raw["stop_to_entry"], bool):
        raise SetupError("Partial exit must be on or off.")
    parts = raw["parts"]
    if not isinstance(parts, list) or not 1 <= len(parts) <= MOST_PARTIAL_EXITS:
        raise SetupError(f"Partial exit takes 1 to {MOST_PARTIAL_EXITS} parts.")
    checked = [_values(part, _PARTIAL_FIELDS, "Partial exit") for part in parts]
    gains = [part["at_pct"] for part in checked]
    if gains != sorted(set(gains)):
        raise SetupError("Partial exit: each part needs a larger gain than the one before.")
    if sum(part["share_pct"] for part in checked) > 99:
        raise SetupError("Partial exit: the parts must add up to less than 100%.")
    return {"on": raw["on"], "parts": checked, "stop_to_entry": raw["stop_to_entry"]}


def _check_opening_range(entry: Mapping[str, Any], opposite: Mapping[str, Any]) -> None:
    """An opening range must be made of whole candles, or its high would be guessed."""
    used = [
        (entry["trigger"], entry["candle"]),
        *((rule, rule["candle"]) for rule in entry["confirmations"]),
        (opposite, entry["candle"]),
    ]
    for rule, candle in used:
        if rule["rule"] == "opening_range" and (rule["values"]["minutes"] % CANDLE_MINUTES[candle]):
            raise SetupError(
                "Opening range breakout: the first minutes must be a multiple of the candle "
                "size, such as 15 minutes with 5-minute candles."
            )


def _check_times(times: Values, keep: Values) -> None:
    if not times["first_entry"] < times["last_entry"] < times["square_off"]:
        raise SetupError(
            "The times must run in order: first entry, last entry, then closing every trade."
        )
    if keep["on"] and not times["first_entry"] < keep["at"] < times["square_off"]:
        raise SetupError(
            "Keep a winning trade for swing: decide after the first entry and before every trade "
            "is closed."
        )
    if times["pause"] and times["pause_from"] >= times["pause_to"]:
        raise SetupError("The pause must end after it starts.")
    if not any(times[day] for day in ("mon", "tue", "wed", "thu", "fri")):
        raise SetupError("Choose at least one day to trade on.")


def _check_exits(setup: Mapping[str, Any]) -> None:
    exits = setup["exits"]
    if exits["stop"]["type"] == "percent" and exits["stop"]["value"] >= 100:
        raise SetupError("Stop loss: the percent must be below 100.")
    entry = setup["entry"]
    if exits["stop"]["type"] == "range" and entry["trigger"]["rule"] != "opening_range":
        raise SetupError("A stop at the opening range needs Opening range breakout as the trigger.")
    if entry["needed"] > len(entry["confirmations"]):
        raise SetupError("More confirmations are needed than you have added.")
    if entry.get("stocks") == "chosen" and not split_symbols(entry["symbols"]):
        raise SetupError("Name at least one stock, or use the day's list from your filters.")
    lock = setup["limits"].get("lock", {"on": False})
    if lock["on"] and lock["keep"] >= lock["reach"]:
        raise SetupError("Lock a profit: the amount to keep must be below the amount to reach.")


def parse_name(raw: Any) -> str:
    """The name a setup is saved under."""
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise SetupError("Give the setup a name.")
    if len(name) > _NAME_LENGTH or not name.isprintable():
        raise SetupError(f"Keep the name to {_NAME_LENGTH} characters on one line.")
    return name


def _check_option(option: Values, setup: Mapping[str, Any]) -> None:
    least, most = option["premium_min"], option["premium_max"]
    if most and least > most:
        raise SetupError("The lowest option price must not be above the highest.")
    if option["flip"] and not setup["exits"]["opposite"]["on"]:
        raise SetupError("To open a trade the other way, turn on Opposite signal under Exit.")
    quantity = setup["quantity"]
    by_risk = quantity["method"] == "risk"
    if by_risk and option["judge_by"] == "index":
        raise SetupError(
            "Quantity from risk needs the stop loss measured on the option price, because an "
            "index level does not say what the option loses."
        )
    if setup["exits"]["partial"]["on"] and not by_risk and quantity["lots"] < 2:  # noqa: PLR2004 - half of one lot cannot be sold
        raise SetupError("Partial exit needs at least 2 lots.")


def _refuse_rules(setup: Mapping[str, Any], form: Form) -> None:
    entry = setup["entry"]
    for used in (entry["trigger"], *entry["confirmations"], setup["exits"]["opposite"]):
        if used["rule"] in form.without_rules:
            raise SetupError(
                f"{RULES[used['rule']].label} needs candles within the day, so a swing setup "
                "cannot use it."
            )


def parse_setup(raw: Any, kind: str = "stock") -> dict[str, Any]:
    """Check a whole setup of one kind from the page or the database.

    Raises:
        SetupError: Naming the setting that is wrong.
    """
    form = FORMS[kind]
    parts = {"entry", "exits", "limits", "quantity", "times"}
    if form.option is not None:
        parts.add("option")
    if not isinstance(raw, dict) or set(raw) != parts:
        raise SetupError("The setup is incomplete. Reload the page.")
    entry_raw, exits_raw, limits_raw = raw["entry"], raw["exits"], raw["limits"]
    if not all(isinstance(part, dict) for part in (entry_raw, exits_raw, limits_raw)):
        raise SetupError("The setup is incomplete. Reload the page.")
    entry_rest = {k: v for k, v in entry_raw.items() if k not in ("trigger", "confirmations")}
    entry = _values(entry_rest, form.entry, "Entry")
    trigger = _rule(entry_raw.get("trigger"), "trigger")
    if not RULES[trigger["rule"]].trigger:
        raise SetupError(
            f"{RULES[trigger['rule']].label} has no direction, so it can only confirm a trade."
        )
    exits_rest = {k: v for k, v in exits_raw.items() if k not in ("opposite", "partial")}
    limits_rest = {k: v for k, v in limits_raw.items() if k != "at_limit"}
    setup = {
        "entry": {
            **entry,
            "trigger": trigger,
            "confirmations": _confirmations(entry_raw.get("confirmations"), entry["candle"], form),
        },
        "exits": {
            **_groups(exits_rest, form.exits, "exit"),
            "opposite": _opposite(exits_raw.get("opposite")),
            "partial": _partial(exits_raw.get("partial")),
        },
        "limits": {
            **_groups(limits_rest, form.limits, "daily limit"),
            "at_limit": _check(limits_raw.get("at_limit"), AT_LIMIT.label, AT_LIMIT),
        },
        "quantity": _values(raw["quantity"], form.quantity, "Quantity"),
        "times": _values(raw["times"], form.times, "Times"),
    }
    _refuse_rules(setup, form)
    _check_opening_range(setup["entry"], setup["exits"]["opposite"])
    if "square_off" in form.times:
        _check_times(setup["times"], setup["exits"].get("keep", {"on": False}))
    _check_exits(setup)
    if form.option is not None:
        setup["option"] = _values(raw["option"], form.option, "Option")
        _check_option(setup["option"], setup)
    return setup


# --- Starting values -------------------------------------------------------


def _defaults(fields: Mapping[str, Setting]) -> dict[str, Any]:
    return {name: setting.default for name, setting in fields.items()}


def rule_with(key: str, **changes: Any) -> dict[str, Any]:
    """A rule at its starting values, with some changed."""
    return {"rule": key, "values": {**_defaults(RULES[key].fields), **changes}}


def starting_setup(trigger: str = "opening_range", kind: str = "stock") -> dict[str, Any]:
    """A setup at its starting values: the trigger, confirmed by Supertrend."""
    form = FORMS[kind]
    candle = form.entry["candle"].default
    setup = {
        "entry": {
            **_defaults(form.entry),
            "trigger": rule_with(trigger),
            "confirmations": [{**rule_with("supertrend"), "candle": candle}],
        },
        "exits": {
            **{key: _defaults(group.fields) for key, group in form.exits.items()},
            "opposite": {"on": False, **rule_with("supertrend")},
            "partial": {
                "on": False,
                "parts": [_defaults(_PARTIAL_FIELDS)],
                "stop_to_entry": True,
            },
        },
        "limits": {
            **{key: _defaults(group.fields) for key, group in form.limits.items()},
            "at_limit": AT_LIMIT.default,
        },
        "quantity": _defaults(form.quantity),
        "times": _defaults(form.times),
    }
    if form.option is not None:
        setup["option"] = _defaults(form.option)
    return setup


def starting_setups(kind: str) -> dict[str, dict[str, Any]]:
    """The setups a trader starts with."""
    if kind == "swing":
        # A setup must name its stocks; NIFTY 50's largest are there to be changed.
        swing = starting_setup("average_cross", kind)
        swing["entry"]["symbols"] = "HDFCBANK, ICICIBANK, INFY, RELIANCE, TCS"
        return {"EMA 10/50 with Supertrend, daily": swing}
    return {
        "Opening range with Supertrend": starting_setup("opening_range", kind),
        "EMA 10/50 with Supertrend": starting_setup("average_cross", kind),
    }


def complete(stored: Mapping[str, Any], kind: str = "stock") -> dict[str, Any]:
    """A stored setup with any setting added since it was saved, at its starting value."""
    start = starting_setup("average_cross", kind)
    whole: dict[str, Any] = {}
    for part, defaults in start.items():
        given = stored.get(part)
        if not isinstance(given, dict):
            # Left as it is, so the check that follows refuses it instead of replacing it.
            return dict(stored)
        whole[part] = {**defaults, **given}
        for name, inner in given.items():
            if part in ("exits", "limits") and isinstance(inner, dict) and name in defaults:
                whole[part][name] = {**defaults[name], **inner}
    return whole


# --- For the page ----------------------------------------------------------


def _describe(fields: Mapping[str, Setting]) -> list[dict[str, Any]]:
    # A list, because the server sorts the names of a JSON object.
    return [
        {
            "id": name,
            "label": setting.label,
            "kind": setting.kind,
            "default": setting.default,
            "min": setting.minimum,
            "max": setting.maximum,
            "whole": setting.whole,
            "unit": setting.unit,
            "choices": [{"value": value, "label": label} for value, label in setting.choices],
            "when": (
                None
                if setting.when is None
                else {"field": setting.when[0], "values": list(setting.when[1])}
            ),
        }
        for name, setting in fields.items()
    ]


def _describe_groups(groups: Mapping[str, Group]) -> list[dict[str, Any]]:
    return [
        {
            "id": key,
            "label": group.label,
            "detail": group.detail,
            "fields": _describe(group.fields),
        }
        for key, group in groups.items()
    ]


def describe(kind: str = "stock") -> dict[str, Any]:
    """Every setting of one kind of setup, in the order the page shows them."""
    form = FORMS[kind]
    return {
        "entry": _describe(form.entry),
        "rules": [
            {
                "id": key,
                "label": rule.label,
                "detail": rule.detail,
                "trigger": rule.trigger,
                "fields": _describe(rule.fields),
            }
            for key, rule in RULES.items()
            if key not in form.without_rules
        ],
        "exits": _describe_groups(form.exits),
        "partial": _describe(_PARTIAL_FIELDS),
        "limits": _describe_groups(form.limits),
        "at_limit": _describe({"at_limit": AT_LIMIT})[0],
        "quantity": _describe(form.quantity),
        "times": _describe(form.times),
        "option": None if form.option is None else _describe(form.option),
        "most_confirmations": MOST_CONFIRMATIONS,
        "most_partial_exits": MOST_PARTIAL_EXITS,
    }
