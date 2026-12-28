"""Saying that the computer slept in market hours."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from desk_world import World, plain, start

from database import trade_desk_db as store
from services.trade_desk import absences

DAY = datetime(2026, 12, 28)


def at(clock: str) -> datetime:
    hour, minute = clock.split(":")
    return DAY.replace(hour=int(hour), minute=int(minute))


def test_an_absence_is_told_once_and_only_when_the_computer_stays_awake():
    clock = absences.Clock()
    # It wakes for a moment at 14:17 and at 14:40, and for good at 16:24.
    times = ["14:05", "14:06", "14:17", "14:40", "16:24", "16:25", "16:26"]
    told = [clock.tick(at(each)) for each in times]
    assert told == [None] * 5 + [(at("14:06"), at("16:24")), None]


def test_a_late_tick_is_no_absence():
    clock = absences.Clock()
    assert [clock.tick(at(each)) for each in ("10:00", "10:03", "10:04")] == [None] * 3


@pytest.mark.parametrize(
    ("since", "until", "part"),
    [
        ("14:06", "16:24", ("14:06", "15:30")),
        ("08:00", "10:00", ("09:15", "10:00")),
        ("15:40", "18:00", None),
        ("08:00", "09:17", None),
    ],
)
def test_only_market_hours_count(since, until, part):
    found = absences.market_part(DAY.date(), at(since), at(until))
    assert found == (part and (at(part[0]), at(part[1])))


def test_a_holiday_has_no_market_hours():
    sunday = timedelta(days=1)
    day = DAY - sunday
    assert absences.market_part(day.date(), at("10:00") - sunday, at("12:00") - sunday) is None


def test_a_trader_with_a_strategy_on_is_told(world: World):
    absences.tell(at("14:06"), at("16:24"), at("16:25"))
    assert store.list_events("me") == []
    start(world, plain())
    before = len(store.list_events("me"))
    absences.tell(at("14:06"), at("16:24"), at("16:25"))
    events = store.list_events("me")
    assert len(events) == before + 1
    assert events[0]["text"].startswith("Your computer was asleep from 14:06 to 15:30")
