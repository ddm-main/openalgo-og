"""What finished trades teach about a setup, and which changes to its settings are worth trying.

Every lesson and suggestion is worked out from the trades by the rules written here. Nothing is
promised by one: ``improving`` tests each on past days before the trader sees a result. No I/O.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np

from services.trade_setups.results import hour_of
from services.trade_setups.rules import Candles
from services.trade_setups.settings import (
    CANDLE_MINUTES,
    FORMS,
    MOST_CONFIRMATIONS,
    RULES,
    minutes_of,
    parse_setup,
    rule_with,
)

Config = dict[str, Any]
Trade = Mapping[str, Any]

#: The most changes tried at once: each is a test of its own.
MOST_SUGGESTIONS = 9
#: How much of the first stop loss a gain must reach to count as having been ahead.
_AHEAD = 0.5
#: Below this much of it a trade never went the right way.
_NEVER = 0.25
#: The stop loss distance, in percent of an option's price, when it is a level of its index.
_OPTION_RISK_PCT = 10.0
#: A thing seen in fewer trades, or a smaller share of them, is left alone.
_FEWEST = 2
_SHARE = 0.1


class Lesson(StrEnum):
    """What one trade shows. The page has the words."""

    TARGET = "target"
    WON = "won"
    CHARGES = "charges"
    CAME_BACK = "came_back"
    GAVE_BACK = "gave_back"
    WRONG_START = "wrong_start"
    DRIFTED = "drifted"


def _on_index(trade: Trade) -> bool:
    """Whether its stop loss and target are levels of its index, not prices of its own."""
    return trade.get("judged_on", trade["symbol"]) != trade["symbol"]


def _risk_pct(trade: Trade) -> float:
    entry, stop = trade["entry_price"], trade["stop"]
    if stop is None or _on_index(trade):
        return _OPTION_RISK_PCT
    return float(abs(entry - stop) / entry * 100)


def _moves(trade: Trade, high: Iterable[float], low: Iterable[float]) -> tuple[float, float]:
    """The furthest a price went for a trade and against it, in percent of its entry price."""
    entry = trade["entry_price"]
    ups = [(price - entry) / entry * 100 for price in high]
    downs = [(price - entry) / entry * 100 for price in low]
    best, worst = max(ups, default=0.0), min(downs, default=0.0)
    return (best, worst) if trade["side"] == "buy" else (-worst, -best)


def study(trade: Trade, candles: Candles | None) -> dict[str, Any]:
    """A trade with how far it went for and against, and the lesson in it.

    ``candles`` are the traded symbol's, to the end of the trade's last day; None when they are
    not known, which leaves what the exits alone show.
    """
    closed = trade["exits"][-1]
    prices = [each["price"] for each in trade["exits"]]
    high, low = list(prices), list(prices)
    after = 0.0
    if candles is not None and len(candles):
        size = candles.minutes * 60
        # A candle the trade was open for only a part of holds prices from outside it.
        inside = (candles.time >= trade["entry_time"]) & (candles.time + size <= closed["time"])
        high += candles.high[inside].tolist()
        low += candles.low[inside].tolist()
        later = candles.time >= closed["time"]
        after = _moves(trade, candles.high[later].tolist(), candles.low[later].tolist())[0]
    best, worst = _moves(trade, high, low)
    best, worst = max(best, 0.0), min(worst, 0.0)
    return {
        **trade,
        "best_pct": round(best, 2),
        "worst_pct": round(worst, 2),
        "lesson": _lesson(trade, best, after).value,
    }


def _lesson(trade: Trade, best: float, after: float) -> Lesson:
    risk = _risk_pct(trade)
    reasons = {each["reason"] for each in trade["exits"]}
    if trade["net"] > 0:
        return Lesson.TARGET if "target" in reasons else Lesson.WON
    if trade["gross"] > 0:
        return Lesson.CHARGES
    if "stop" in reasons and after >= risk * _AHEAD:
        return Lesson.CAME_BACK
    if best >= risk * _AHEAD:
        return Lesson.GAVE_BACK
    if best < risk * _NEVER:
        return Lesson.WRONG_START
    return Lesson.DRIFTED


def groups(studied: Sequence[Trade]) -> list[dict[str, Any]]:
    """How many trades each lesson has and what they made, the costliest first."""
    found: dict[str, list[float]] = defaultdict(list)
    for trade in studied:
        found[trade["lesson"]].append(trade["net"])
    rows = [
        {"lesson": lesson, "trades": len(nets), "net": round(sum(nets), 2)}
        for lesson, nets in found.items()
    ]
    return sorted(rows, key=lambda row: row["net"])


@dataclass(frozen=True, slots=True)
class Suggestion:
    """A change worth testing, why, and how it is made to a setup."""

    key: str
    title: str
    because: str
    change: Callable[[Config], Config]


def _with(part: str, group: str, **values: Any) -> Callable[[Config], Config]:
    """A change of some values of one group, such as the stop loss of the exits."""
    return lambda setup: {
        **setup,
        part: {**setup[part], group: {**setup[part][group], **values}},
    }


def _set(part: str, **values: Any) -> Callable[[Config], Config]:
    return lambda setup: {**setup, part: {**setup[part], **values}}


def _confirmed_by(rule: dict[str, Any]) -> Callable[[Config], Config]:
    def change(setup: Config) -> Config:
        entry = setup["entry"]
        needed = entry.get("needed", 0)
        return {
            **setup,
            "entry": {
                **entry,
                "confirmations": [
                    *entry["confirmations"],
                    {**rule, "candle": entry["candle"]},
                ],
                # One more has to agree, not one of the same number.
                "needed": needed + 1 if needed else 0,
            },
        }

    return change


def _enough(count: int, trades: Sequence[Trade]) -> bool:
    return count >= max(_FEWEST, len(trades) * _SHARE)


def _of(trades: Sequence[Trade], *lessons: Lesson) -> list[Trade]:
    return [trade for trade in trades if trade["lesson"] in lessons]


def _net(trades: Iterable[Trade]) -> float:
    return float(sum(trade["net"] for trade in trades))


def _stop(setup: Config, trades: Sequence[Trade]) -> list[Suggestion]:
    stop, back = setup["exits"]["stop"], _of(trades, Lesson.CAME_BACK)
    if stop["type"] == "range" or not _enough(len(back), trades):
        return []
    value = round(stop["value"] * 1.5, 2)
    return [
        Suggestion(
            "wider_stop",
            f"Stop loss further away: {value:g} in place of {stop['value']:g}",
            f"{len(back)} of {len(trades)} trades hit the stop loss and the price then went "
            "the right way.",
            _with("exits", "stop", value=value),
        )
    ]


def _protect(setup: Config, trades: Sequence[Trade]) -> list[Suggestion]:
    given, exits = _of(trades, Lesson.GAVE_BACK), setup["exits"]
    if not _enough(len(given), trades) or any(map(_on_index, trades)):
        return []
    reached = float(np.median([trade["best_pct"] for trade in given]))
    after = max(0.2, round(reached * 0.6, 1))
    because = (
        f"{len(given)} of {len(trades)} trades were ahead, half of them by {reached:.1f}% or "
        "more, and still ended in a loss."
    )
    found = []
    if not exits["to_entry"]["on"] or exits["to_entry"]["after_pct"] > after:
        found.append(
            Suggestion(
                "to_entry",
                f"Move the stop loss to the entry price after a gain of {after:g}%",
                because,
                _with("exits", "to_entry", on=True, after_pct=after),
            )
        )
    trail = exits["trail"]
    if not trail["on"] or (trail["type"] in ("smooth", "steps") and trail["start_pct"] > after):
        behind = max(0.1, round(after / 2, 2))
        found.append(
            Suggestion(
                "sooner_trail",
                f"Trailing stop from a gain of {after:g}%, staying {behind:g}% behind",
                because,
                _with(
                    "exits",
                    "trail",
                    on=True,
                    type="smooth",
                    start_pct=after,
                    distance_pct=behind,
                ),
            )
        )
    return found


#: A target that fewer trades than this share reach is too far to matter.
_REACHED = 0.15
#: The share of trades that get at least as far as the target suggested instead.
_WITHIN_REACH = 0.4
_ENOUGH_FOR_TARGET = 5


def _target(setup: Config, trades: Sequence[Trade]) -> list[Suggestion]:
    target, hit = setup["exits"]["target"], _of(trades, Lesson.TARGET)
    if (
        not target["on"]
        or target["type"] != "percent"
        or len(trades) < _ENOUGH_FOR_TARGET
        or len(hit) >= len(trades) * _REACHED
        or any(map(_on_index, trades))
    ):
        return []
    moves = [trade["best_pct"] for trade in trades]
    value = round(float(np.quantile(moves, 1 - _WITHIN_REACH)), 1)
    if not 0.3 <= value <= target["value"] * 0.8:  # noqa: PLR2004 - below it charges take it all
        return []
    return [
        Suggestion(
            "nearer_target",
            f"Target at {value:g}% in place of {target['value']:g}%",
            f"{len(hit)} of {len(trades)} trades reached the target. {_WITHIN_REACH:.0%} of them "
            f"went {value:g}% or more the right way.",
            _with("exits", "target", value=value),
        )
    ]


#: Rules that keep a trade out when the price has no direction or no one is trading.
_CONFIRMERS = ("adx", "volume", "supertrend", "vwap")
_MOST_CONFIRMERS = 3
_WRONG_SHARE = 0.25


def _confirm(setup: Config, kind: str, trades: Sequence[Trade]) -> list[Suggestion]:
    wrong, entry = _of(trades, Lesson.WRONG_START), setup["entry"]
    if len(wrong) < _FEWEST or len(wrong) < len(trades) * _WRONG_SHARE:
        return []
    if len(entry["confirmations"]) >= MOST_CONFIRMATIONS:
        return []
    used = {rule["rule"] for rule in (entry["trigger"], *entry["confirmations"])}
    new = [key for key in _CONFIRMERS if key not in used and key not in FORMS[kind].without_rules]
    return [
        Suggestion(
            f"confirm_{key}",
            f"Trade only when {RULES[key].label} agrees too",
            f"{len(wrong)} of {len(trades)} trades never went the right way, so the signal came "
            "when there was no real move.",
            _confirmed_by(rule_with(key)),
        )
        for key in new[:_MOST_CONFIRMERS]
    ]


_ENOUGH_FOR_NIFTY = 5


def _nifty(setup: Config, trades: Sequence[Trade]) -> list[Suggestion]:
    if setup["entry"].get("with_nifty") is not False or len(trades) < _ENOUGH_FOR_NIFTY:
        return []
    lost = sum(trade["net"] < 0 for trade in trades)
    return [
        Suggestion(
            "with_nifty",
            "Buy only when NIFTY is up on the day, and sell only when it is down",
            f"{lost} of {len(trades)} trades lost, and none was checked against the market's "
            "direction.",
            _set("entry", with_nifty=True),
        )
    ]


_ENOUGH_IN_HOUR = 3


def _hours(setup: Config, kind: str, trades: Sequence[Trade]) -> list[Suggestion]:
    """Leave out the first or the last hour of entries when it alone loses the most."""
    by_hour: dict[int, list[Trade]] = defaultdict(list)
    for trade in trades:
        by_hour[hour_of(trade)].append(trade)
    if kind == "swing" or len(by_hour) < 3:  # noqa: PLR2004 - one hour must stay in the middle
        return []
    times, found = setup["times"], []
    first, last = min(by_hour), max(by_hour)
    for hour, name, key, value in (
        (first, "first", "first_entry", f"{first + 1:02d}:00"),
        (last, "last", "last_entry", f"{last:02d}:00"),
    ):
        lost = _net(by_hour[hour])
        others = [_net(each) for at, each in by_hour.items() if at != hour]
        if len(by_hour[hour]) < _ENOUGH_IN_HOUR or lost >= 0 or lost > min(others):
            continue
        new = {**times, key: value}
        if minutes_of(new["first_entry"]) >= minutes_of(new["last_entry"]):
            continue
        found.append(
            Suggestion(
                f"{name}_hour",
                f"{'No trade before' if name == 'first' else 'No new trade after'} {value}",
                f"The {len(by_hour[hour])} trades opened from {hour}:00 to {hour}:59 lost "
                f"{-lost:,.0f} rupees, more than any other hour.",
                _set("times", **{key: value}),
            )
        )
    return found


_ENOUGH_ON_SIDE = 5


def _side(setup: Config, trades: Sequence[Trade]) -> list[Suggestion]:
    if setup["entry"]["direction"] != "both":
        return []
    sides = {side: [trade for trade in trades if trade["side"] == side] for side in ("buy", "sell")}
    if min(len(each) for each in sides.values()) < _ENOUGH_ON_SIDE:
        return []
    better, worse = sorted(sides, key=lambda side: _net(sides[side]), reverse=True)
    if _net(sides[better]) <= 0 or _net(sides[worse]) >= 0:
        return []
    return [
        Suggestion(
            f"only_{better}",
            f"Take only {better} trades",
            f"Its {better} trades made {_net(sides[better]):,.0f} rupees and its {worse} trades "
            f"lost {-_net(sides[worse]):,.0f}.",
            _set("entry", direction=better),
        )
    ]


_LARGER = "15m"
_ENOUGH_FOR_CANDLE = 5


def _on_larger_candles(setup: Config) -> Config:
    """The setup on larger candles, with the rules that confirm it on none that do not fit them."""
    entry, size = setup["entry"], CANDLE_MINUTES[_LARGER]
    fitting = [
        rule if CANDLE_MINUTES[rule["candle"]] % size == 0 else {**rule, "candle": _LARGER}
        for rule in entry["confirmations"]
    ]
    return {**setup, "entry": {**entry, "candle": _LARGER, "confirmations": fitting}}


def _candle(setup: Config, kind: str, trades: Sequence[Trade]) -> list[Suggestion]:
    now = setup["entry"]["candle"]
    if kind == "swing" or CANDLE_MINUTES[now] >= CANDLE_MINUTES[_LARGER]:
        return []
    charges = sum(trade["charges"] for trade in trades)
    gross = sum(trade["gross"] for trade in trades)
    if len(trades) < _ENOUGH_FOR_CANDLE or charges < abs(gross):
        return []
    return [
        Suggestion(
            "larger_candle",
            "Read signals from 15-minute candles, for fewer and larger moves",
            f"Charges were {charges:,.0f} rupees, more than the {abs(gross):,.0f} the trades moved.",
            _on_larger_candles,
        )
    ]


def _late(setup: Config) -> list[Suggestion]:
    entry = setup["entry"]
    if entry.get("late") is not False or entry["stocks"] == "chosen":
        return []
    return [
        Suggestion(
            "late",
            "Also take a signal that came before the stock was on the list",
            "A stock joins your list after it has moved, so its signal has often come already.",
            _set("entry", late=True),
        )
    ]


def suggest(setup: Config, kind: str, studied: Sequence[Trade]) -> list[Suggestion]:
    """The changes these trades speak for, the ones about how trades end first."""
    found = [
        *_stop(setup, studied),
        *_protect(setup, studied),
        *_target(setup, studied),
        *_hours(setup, kind, studied),
        *_side(setup, studied),
        *_candle(setup, kind, studied),
        *_late(setup),
        *_confirm(setup, kind, studied),
        *_nifty(setup, studied),
    ]
    return found[:MOST_SUGGESTIONS]


def together(changes: Sequence[Suggestion]) -> Suggestion:
    """Several changes as one."""

    def change(setup: Config) -> Config:
        for each in changes:
            setup = each.change(setup)
        return setup

    titles = "; ".join(each.title for each in changes)
    return Suggestion(
        "together",
        "The changes that helped, together",
        f"Each of these did better than your strategy in the earlier days: {titles}.",
        change,
    )


def changed(setup: Config, kind: str, suggestion: Suggestion) -> Config:
    """The setup with a change made to it, checked as if the trader had typed it.

    Raises:
        SetupError: When the change does not fit the rest of the setup.
    """
    return parse_setup(suggestion.change(setup), kind)


__all__ = ["Lesson", "Suggestion", "changed", "groups", "study", "suggest", "together"]
