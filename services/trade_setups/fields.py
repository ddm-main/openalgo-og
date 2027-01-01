"""Every setting of a trade setup: its label, its limits and its starting value. No I/O.

A setting is defined here and nowhere else. ``settings`` checks a setup against
these and describes them to the page.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

Values = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Setting:
    """One value a trader can change."""

    label: str
    kind: Literal["number", "choice", "switch", "time", "symbols", "dates"]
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
            "extra_pct": _number("Past it by", 0, 0, 5, "%"),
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
        "Price crosses VWAP, the day's average price.",
        {"extra_pct": _number("Past it by", 0, 0, 5, "%")},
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
        "The trend is strong enough, up or down.",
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
        "The main line crosses its signal line and is not already too high or too low.",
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
        {"extra_pct": _number("Past it by", 0, 0, 5, "%")},
    ),
    "pivot_range": Rule(
        "Central pivot range",
        "Price closes above or below the range around yesterday's average price.",
        {"extra_pct": _number("Past it by", 0, 0, 5, "%")},
    ),
    "strong_candle": Rule(
        "Strong candle",
        "The candle rose and closed near its high for a buy, or fell and closed near its low "
        "for a sell.",
        {"within_pct": _number("Closes within", 25, 1, 50, "% of the candle from that end")},
        trigger=False,
    ),
    "volume": Rule(
        "Volume",
        "The candle traded more than the ones before it, up or down.",
        {
            "times": _number("At least", 1.5, 0.1, 50, "x the average"),
            "length": _count("Average of", 20, 2, 200, "candles"),
        },
        trigger=False,
    ),
}

#: Rules with a price level known before it is crossed, so a trade can open at the crossing.
LEVEL_RULES = frozenset({"opening_range", "previous_day", "pivot_range", "donchian"})

MOST_CONFIRMATIONS = 5
MOST_SYMBOLS = 50
MOST_PARTIAL_EXITS = 3

ENTRY: dict[str, Setting] = {
    "candle": _choice("Candle size", "5m", *CANDLES),
    "direction": _choice(
        "Trade", "both", ("both", "Buy and sell"), ("buy", "Buy only"), ("sell", "Sell only")
    ),
    "when": _choice(
        "Enter",
        "close",
        ("close", "When the candle closes"),
        ("cross", "As soon as the price crosses the level"),
    ),
    "again": _count(
        "Enter the same stock again after a stop loss, at most (0 means never)", 0, 0, 10, "times"
    ),
    "late": _switch("Also take a signal that came before the stock was on the list"),
    "needed": _count("Confirmations needed (0 means all)", 0, 0, MOST_CONFIRMATIONS),
    "most_run_pct": _number(
        "Skip a stock already up or down more than (0 means no limit)", 0, 0, 100, "%"
    ),
    "near_limit_pct": _number(
        "Skip a stock this close to its daily price limit (0 means do not check)", 1, 0, 20, "%"
    ),
    "with_nifty": _switch("Buy only when NIFTY is up on the day, sell only when it is down"),
    "order": _choice(
        "Order",
        "market",
        ("market", "Market"),
        ("limit", "Limit"),
    ),
    "limit_pct": _when(
        _number("At most this far from the signal price", 0.1, 0, 10, "%"), "order", "limit"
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
    "least_score": _count("Skip a signal that scores below (0 takes every signal)", 0, 0, 100),
    "spread_pct": _number(
        "Skip when the buy and sell prices are apart by more than (0 means no limit)",
        0.2,
        0,
        100,
        "%",
    ),
    "first": _choice(
        "When several stocks signal together, take first",
        "volume",
        ("volume", "The one with the most extra volume"),
        ("move", "The biggest move today"),
        ("score", "The best score"),
        ("list", "The first on the list"),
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
        "Always on. Closes the trade at a loss you choose.",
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
            "most_pct": _when(
                _number("Never further than (0 means no limit)", 4, 0, 99, "%"), "type", "atr"
            ),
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
                ("smooth", "The best price, all the time"),
                ("steps", "The best price, in steps"),
                ("supertrend", "Supertrend"),
                ("average", "A moving average"),
            ),
            "start_pct": _when(
                _number("Start after a gain of", 1, 0.01, 100, "%"), "type", "smooth", "steps"
            ),
            "distance_pct": _when(_number("Stay behind by", 0.5, 0.01, 100, "%"), "type", "smooth"),
            "step_pct": _when(
                _number("Move up for every gain of", 0.5, 0.01, 100, "%"), "type", "steps"
            ),
            "length": _when(_count("Length", 10, 1, 500), "type", "supertrend", "average"),
            "factor": _when(_number("Factor", 2, 0.1, 20), "type", "supertrend"),
            "average": _when(_choice("Average", "ema", *_AVERAGES), "type", "average"),
        },
    ),
    "to_entry": Group(
        "Move stop to entry price",
        "After a gain you choose, the stop loss moves to your entry price.",
        {
            "on": _switch("On"),
            "after_pct": _number("After a gain of", 1, 0.01, 100, "%"),
            "extra_pct": _number("Past the entry price by", 0.1, 0, 10, "%"),
        },
    ),
    "time_limit": Group(
        "Time limit",
        "Closes a trade that is not moving enough.",
        {
            "on": _switch("On"),
            "minutes": _count("After", 60, 1, 375, "minutes"),
            "below_pct": _number("When the gain is below", 0.3, -100, 100, "%"),
        },
    ),
    "add": Group(
        "Buy more in a winning trade",
        "Buys more after a gain while the entry rules still agree. The stop loss moves up each "
        "time, so the whole trade never risks more than the first buy did.",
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
            "beyond_pct": _number("Place it past the stop loss by", 0.2, 0, 20, "%"),
        },
    ),
}

#: What happens to open trades when a limit ends the day. Each limit has its own.
AT_LIMIT = _choice(
    "Open trades then",
    "keep",
    ("keep", "Stay open with their stop loss"),
    ("close", "Close at once"),
)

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
            "at_limit": AT_LIMIT,
        },
    ),
    "week": Group(
        "Loss for the week",
        "No new trades until next Monday once the week has lost this much.",
        {
            "on": _switch("On"),
            "by": _choice("Set by", "rupees", ("rupees", "Rupees"), ("percent", "% of capital")),
            "rupees": _when(_number("Stop after losing", 5000, 1, 1e8, "rupees"), "by", "rupees"),
            "percent": _when(
                _number("Stop after losing", 5, 0.01, 100, "% of capital"), "by", "percent"
            ),
            "at_limit": AT_LIMIT,
        },
    ),
    "month": Group(
        "Loss for the month",
        "No new trades until the 1st of next month once the month has lost this much.",
        {
            "on": _switch("On"),
            "by": _choice("Set by", "rupees", ("rupees", "Rupees"), ("percent", "% of capital")),
            "rupees": _when(_number("Stop after losing", 10_000, 1, 1e8, "rupees"), "by", "rupees"),
            "percent": _when(
                _number("Stop after losing", 10, 0.01, 100, "% of capital"), "by", "percent"
            ),
            "at_limit": AT_LIMIT,
        },
    ),
    "stops": Group(
        "Stop losses hit in the day",
        "A trailing stop that closes at a loss before charges counts. One that closes above it does not.",
        {
            "on": _switch("On", True),
            "count": _count("Stop after", 3, 1, 100, "stop losses"),
            "at_limit": AT_LIMIT,
        },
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
            "at_limit": _when(AT_LIMIT, "then", "stop"),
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
    "same_side": Group(
        "Open on the same side",
        "Buys lose together when the market falls, and sells when it rises.",
        {"on": _switch("On"), "count": _count("At most", 2, 1, 100, "buys, and as many sells")},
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
            "by": _choice("Set by", "rupees", ("rupees", "Rupees"), ("percent", "% of capital")),
            "rupees": _when(
                _number("Stop after making", 3000, 1, 100_000_000, "rupees"), "by", "rupees"
            ),
            "percent": _when(
                _number("Stop after making", 3, 0.01, 1000, "% of capital"), "by", "percent"
            ),
            "at_limit": AT_LIMIT,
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

QUANTITY: dict[str, Setting] = {
    "capital": _number("Capital for this strategy", 100_000, 1_000, 1_000_000_000, "rupees"),
    "method": _choice(
        "Quantity from",
        "risk",
        ("risk", "The most to lose on a trade, in rupees"),
        ("risk_pct", "The most to lose on a trade, in % of capital"),
        ("fixed", "A fixed number of shares"),
        ("money", "A fixed amount of money"),
    ),
    "risk": _when(
        _number("Most to lose on a trade", 500, 1, 100_000_000, "rupees"), "method", "risk"
    ),
    "risk_pct": _when(
        _number("Most to lose on a trade", 0.5, 0.01, 100, "% of capital"), "method", "risk_pct"
    ),
    "shares": _when(_count("Shares", 1, 1, 1_000_000), "method", "fixed"),
    "money": _when(
        _number("Money for each trade", 20_000, 1, 1_000_000_000, "rupees"), "method", "money"
    ),
    "most_by": _choice(
        "Most money in one stock", "percent", ("percent", "% of capital"), ("rupees", "Rupees")
    ),
    "most_in_one_pct": _when(
        _number("At most", 20, 0.1, 100, "% of capital"), "most_by", "percent"
    ),
    "most_in_one_rupees": _when(
        _number("At most", 20_000, 1, 1_000_000_000, "rupees"), "most_by", "rupees"
    ),
    "least_value": _number(
        "Skip a trade smaller than (0 means take any size)", 0, 0, 1_000_000_000, "rupees"
    ),
    "most_charges_pct": _number(
        "Skip a trade when charges are more than (0 means no limit)",
        0,
        0,
        100,
        "% of what it makes at the target",
    ),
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
    "skip_dates": Setting("Do not trade on", "dates", ""),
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
    #: One part of a partial exit.
    partial: Mapping[str, Setting]
    option: Mapping[str, Setting] | None = None
    #: Rules this kind cannot use, and why not, for the trader.
    without_rules: frozenset[str] = frozenset()
    why_without: str = ""
    #: Settings this kind had once, as ``part.group`` or ``part.group.field``. A strategy saved with
    #: one is read without it.
    dropped: frozenset[str] = frozenset()


def _with(group: Group, **fields: Setting) -> Group:
    return replace(group, fields={**group.fields, **fields})


def _partial(gain: float) -> dict[str, Setting]:
    return {
        "at_pct": _number("Gain", gain, 0.01, 100, "%"),
        "share_pct": _count("Part to sell", 50, 1, 99, "%"),
    }


def _without(fields: Mapping[str, Any], *names: str) -> dict[str, Any]:
    return {name: value for name, value in fields.items() if name not in names}


#: Entry settings only an intraday stock setup has.
_WITHIN_THE_DAY = ("when", "again", "late", "near_limit_pct")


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
            most_pct=replace(EXITS["stop"].fields["most_pct"], default=0),
        ),
        "target": _with(
            EXITS["target"], value=replace(EXITS["target"].fields["value"], default=40)
        ),
        "trail": _with(
            EXITS["trail"],
            type=_choice(
                "Follow",
                "smooth",
                ("smooth", "The best price, all the time"),
                ("steps", "The best price, in steps"),
            ),
            start_pct=replace(trail["start_pct"], default=20),
            distance_pct=replace(trail["distance_pct"], default=10),
            step_pct=replace(trail["step_pct"], default=10),
        ),
        "to_entry": _with(
            EXITS["to_entry"],
            after_pct=replace(to_entry["after_pct"], default=20),
            # Buying and selling one lot costs about this much of what it costs.
            extra_pct=replace(to_entry["extra_pct"], default=1),
        ),
        "time_limit": _with(
            EXITS["time_limit"],
            below_pct=replace(EXITS["time_limit"].fields["below_pct"], default=5),
        ),
        "add": Group(
            EXITS["add"].label,
            "Buys more of the same option after a gain while the entry rules still agree. The "
            "stop loss moves up each time, so the whole trade never risks more than the first "
            "buy did.",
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
        # One index is traded, one trade at a time, so limits for each stock would only repeat
        # the trades in the day.
        **_without(LIMITS, "same_side", "per_stock", "open"),
        "wait": replace(LIMITS["wait"], fields=_without(LIMITS["wait"].fields, "scope")),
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
            ("risk", "The most to lose on a trade, in rupees"),
            ("risk_pct", "The most to lose on a trade, in % of capital"),
        ),
        "lots": _when(_count("Lots for each trade", 1, 1, 1000, "lots"), "method", "fixed"),
        "risk": QUANTITY["risk"],
        "risk_pct": QUANTITY["risk_pct"],
        "most_charges_pct": QUANTITY["most_charges_pct"],
    }
    entry = _without(
        ENTRY, *_WITHIN_THE_DAY, "with_nifty", "first", "most_stocks", "stocks", "symbols"
    )
    entry["spread_pct"] = replace(entry["spread_pct"], default=1)
    entry["most_late_pct"] = replace(entry["most_late_pct"], default=0.3)
    entry["most_run_pct"] = replace(
        entry["most_run_pct"],
        label="Skip when the index is already up or down more than (0 means no limit)",
    )
    return Form(
        entry,
        exits,
        limits,
        quantity,
        TIMES,
        _partial(20),
        OPTION,
        without_rules=frozenset({"vwap", "volume"}),
        why_without="needs traded volume, which an index does not have, so an option strategy "
        "cannot use it",
        dropped=frozenset({"limits.per_stock", "limits.open", "limits.wait.scope"}),
    )


def _swing_form() -> Form:
    entry = {
        **_without(ENTRY, *_WITHIN_THE_DAY),
        "candle": _choice("Candle size", "1d", ("1d", "1 day")),
        "direction": _choice("Trade", "buy", ("buy", "Buy only")),
        "stocks": replace(
            ENTRY["stocks"],
            default="chosen",
            choices=(
                ("filters", "The day's list from my swing filters"),
                ("chosen", "Stocks I choose"),
            ),
        ),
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
        "to_entry": _with(
            EXITS["to_entry"],
            after_pct=replace(EXITS["to_entry"].fields["after_pct"], default=5),
            extra_pct=replace(EXITS["to_entry"].fields["extra_pct"], default=0.5),
        ),
        "time_limit": _with(
            EXITS["time_limit"],
            minutes=_count("After", 15, 1, 365, "days"),
            below_pct=replace(EXITS["time_limit"].fields["below_pct"], default=2),
        ),
    }
    limits = _without(LIMITS, "wait", "lock", "profit", "same_side")
    limits["losses_in_row"] = Group(
        "Losing trades in a row",
        "Counted over the trades closed on one day.",
        {
            "on": _switch("On", True),
            "count": _count("Stop for the day after", 2, 1, 100),
            "at_limit": AT_LIMIT,
        },
    )
    times = {"first_entry": _time("Review and enter at", "09:20")}
    return Form(
        entry,
        exits,
        limits,
        QUANTITY,
        times,
        _partial(5),
        without_rules=frozenset({"opening_range", "vwap"}),
        why_without="needs candles within the day, so a swing strategy cannot use it",
    )


#: Only an intraday stock trade can be kept: options always close the same day.
KEEP = Group(
    "Keep a winning trade for swing",
    "Keeps a buy that made at least what it risked while the daily Supertrend is up, by selling "
    "it and buying it again for delivery. A price can jump past a stop loss overnight.",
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
    "stock": Form(ENTRY, {**EXITS, "keep": KEEP}, LIMITS, QUANTITY, TIMES, _partial(1)),
    "option": _option_form(),
    "swing": _swing_form(),
}
