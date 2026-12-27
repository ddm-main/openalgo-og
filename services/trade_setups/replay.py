"""A tested day told minute by minute: what was watched, opened, closed and refused. No I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from services.trade_setups.results import date_of
from services.trade_setups.rules import MARKET_OPEN
from services.trade_setups.simulate import Walk, Watched

Event = dict[str, Any]

#: What comes first when several things happen in one minute.
_ORDER = {"watching": 0, "more": 1, "closed": 2, "part": 2, "opened": 3, "skipped": 4, "ended": 5}


def _place(event: Event) -> tuple[int, float]:
    """Where an event goes among a day's: by its time, then by kind."""
    order: float = _ORDER[event["kind"]]
    # A trade that opened and closed in one minute is told in that order.
    return event["time"], order + 1.5 if event.pop("just_opened", False) else order


def _midnight(day: int) -> int:
    return day * 86_400 - 19_800


def _watching(day: int, watched: Iterable[Watched]) -> list[Event]:
    """One event for each minute stocks joined the list, the first at the opening."""
    joined: dict[int, list[str]] = {}
    for stock in watched:
        joined.setdefault(max(stock.from_minute, MARKET_OPEN), []).append(stock.symbol)
    return [
        {"time": _midnight(day) + minute * 60, "kind": "watching", "symbols": symbols}
        for minute, symbols in joined.items()
    ]


def _of_trade(trade: Mapping[str, Any]) -> list[Event]:
    about = {"symbol": trade["symbol"], "side": trade["side"]}
    events: list[Event] = [
        {
            **about,
            "time": trade["entry_time"],
            "kind": "opened",
            "price": trade["first_price"],
            "quantity": trade["quantity"] - sum(buy["quantity"] for buy in trade["more"]),
            "why": trade["why"],
        }
    ]
    events += [{**about, **buy, "kind": "more"} for buy in trade["more"]]
    last = len(trade["exits"]) - 1
    for place, part in enumerate(trade["exits"]):
        closed = place == last
        events.append(
            {
                **about,
                "just_opened": part["time"] == trade["entry_time"],
                "time": part["time"],
                "kind": "closed" if closed else "part",
                "price": part["price"],
                "quantity": part["quantity"],
                "reason": part["reason"],
                "net": trade["net"] if closed else None,
            }
        )
    return events


def story(
    walks: Mapping[str, Walk], lists: Mapping[int, Sequence[Watched]], days: Iterable[int]
) -> list[dict[str, Any]]:
    """Each day's events in the order they happened.

    Args:
        walks: The setups that traded together, by name. One alone is not named in the events.
        lists: The stocks watched each day, by day number.
        days: The days to tell, by day number.
    """
    named = len(walks) > 1
    told = []
    for day in days:
        events = _watching(day, lists.get(day, ()))
        for name, walk in walks.items():
            own: list[Event] = []
            for trade in walk.trades:
                own += _of_trade(trade)
            own += [{**skipped, "kind": "skipped"} for skipped in walk.skipped]
            if day in walk.ended:
                own.append({"time": walk.ended_at[day], "kind": "ended", "reason": walk.ended[day]})
            first = _midnight(day)
            events += [
                {**event, "setup": name} if named else event
                for event in own
                if first <= event["time"] < first + 86_400
            ]
        events.sort(key=_place)
        told.append({"date": date_of(day), "events": events})
    return told


__all__ = ["story"]
