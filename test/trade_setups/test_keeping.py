"""Keeping a winning intraday trade for swing in a past test, and its settings."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import numpy as np
import pytest

from services.stock_filter.clock import IST
from services.trade_setups import keeping, replay, simulate
from services.trade_setups.rules import Candles
from services.trade_setups.settings import SetupError, complete, parse_setup, starting_setup

DAY = date(2026, 12, 21)
NUMBER = (DAY - date(1970, 1, 1)).days
Prices = Callable[[int], float]


def keeping_setup(**changes: Any) -> dict[str, Any]:
    """100 shares with a 1 rupee stop, bought when the first 15 minutes' high is passed."""
    setup = starting_setup("opening_range", "stock")
    setup["entry"]["near_limit_pct"] = 0
    setup["entry"].update(confirmations=[], with_nifty=False, most_run_pct=0, most_late_pct=0)
    for name in ("trail", "partial", "to_entry", "opposite", "time_limit", "target"):
        setup["exits"][name]["on"] = False
    setup["exits"]["stop"].update(type="points", value=1)
    setup["exits"]["keep"].update(on=True, **changes)
    setup["quantity"].update(method="fixed", shares=100, capital=1_000_000, most_in_one_pct=100)
    return parse_setup(setup, "stock")


def day_of(number: int, price: Prices) -> Candles:
    """A whole day of 5-minute candles, each at one price given by its minute of the day."""
    minutes = np.arange(9 * 60 + 15, 15 * 60 + 30, 5)
    values = np.array([price(int(minute)) for minute in minutes], dtype=float)
    return Candles(
        time=number * 86_400 - 19_800 + minutes * 60,
        open=values,
        high=values,
        low=values,
        close=values,
        volume=np.full(len(minutes), 100.0),
        minutes=5,
    )


def first_day(late: float = 102) -> Candles:
    """The range is 99, the break and the buy are at 100, and the price is ``late`` from 11:00."""
    return day_of(NUMBER, lambda at: 99 if at < 570 else 100 if at < 660 else late)


def walked(
    setup: dict[str, Any],
    first: Candles,
    later: dict[int, Prices] | None = None,
    up: dict[int, bool | None] | None = None,
    shared: simulate.Shared | None = None,
    finish: bool = True,
) -> simulate.Walk:
    """The first day, then each later one, counted from it."""
    later, up = later or {}, up or {}

    def candles(_symbol: str, day: int) -> Candles | None:
        price = later.get(day - NUMBER)
        return None if price is None else day_of(day, price)

    delivery = simulate.Delivery(
        lambda _action, _value: 10.0, lambda _symbol, day: up.get(day - NUMBER, True), candles
    )
    stock = simulate.for_days(setup, first, {NUMBER})
    walk = simulate.Walk(
        setup, {"AAA": stock}, lambda _action, _value: 1.0, 0, shared=shared, delivery=delivery
    )
    walk.day(NUMBER, [simulate.Watched("AAA", "both", 0)])
    for day in later:
        walk.day(NUMBER + day, [])
    if finish:
        walk.finish(NUMBER + max(later, default=0))
    return walk


def exits(walk: simulate.Walk) -> list[tuple[str, float]]:
    return [(trade["exits"][-1]["reason"], trade["exits"][-1]["price"]) for trade in walk.trades]


def at_time(trade: dict[str, Any]) -> tuple[int, str]:
    """How many days after the first a trade closed, and when."""
    closed = datetime.fromtimestamp(trade["exits"][-1]["time"], IST)
    return (closed.date() - DAY).days, f"{closed:%H:%M}"


def test_a_winning_buy_becomes_a_delivery_trade_with_its_own_charges():
    walk = walked(keeping_setup(), first_day(), {1: lambda _at: 104, 2: lambda _at: 113})
    intraday, kept = walk.trades
    assert exits(walk) == [("kept", 102), ("target", 113)]
    assert at_time(intraday) == (0, "15:00")
    assert at_time(kept) == (2, "09:15")
    assert (intraday["charges"], kept["charges"]) == (2, 20)
    assert (kept["kept"], kept["quantity"], kept["stop"]) == (True, 100, pytest.approx(96.9))
    assert kept["net"] == pytest.approx(1080)
    assert "kept" not in intraday


@pytest.mark.parametrize(
    ("late", "up", "changes"),
    [(100.9, True, {}), (102, False, {}), (102, None, {}), (102, True, {"on": False})],
)
def test_nothing_else_is_kept(late, up, changes):
    setup = keeping_setup()
    setup["exits"]["keep"].update(changes)
    assert exits(walked(setup, first_day(late), up={0: up})) == [("square_off", late)]


def test_the_daily_trend_turning_down_closes_it_at_twenty_past_nine():
    walk = walked(keeping_setup(), first_day(), {1: lambda _at: 103}, {1: False})
    assert exits(walk)[1] == ("daily_trend", 103)
    assert at_time(walk.trades[1]) == (1, "09:20")


def test_a_gap_past_its_stop_loss_loses_more_than_planned():
    walk = walked(keeping_setup(), first_day(), {1: lambda _at: 90})
    assert exits(walk)[1] == ("stop", 90)


def test_its_trailing_stop_follows_the_days_after():
    prices: dict[int, Prices] = {1: lambda _at: 109, 2: lambda _at: 105}
    walk = walked(keeping_setup(trail_after_pct=5, trail_pct=3), first_day(), prices)
    assert exits(walk)[1][0] == "trailing_stop"
    assert at_time(walk.trades[1])[0] == 2


def test_it_closes_after_the_days_allowed():
    days: dict[int, Prices] = dict.fromkeys((1, 2, 3), lambda _at: 103)
    walk = walked(keeping_setup(days=2), first_day(), days)
    assert exits(walk)[1][0] == "time_limit"
    assert at_time(walk.trades[1]) == (2, "09:20")


def test_a_day_without_prices_leaves_it_open():
    walk = walked(keeping_setup(), first_day(), {2: lambda _at: 113})
    assert at_time(walk.trades[1]) == (2, "09:15")
    assert exits(walked(keeping_setup(), first_day()))[1] == ("test_end", 102)


def test_the_money_left_limits_how_many_are_bought_again():
    shared = simulate.Shared(10_150, 1, None)
    walk = walked(keeping_setup(), first_day(), shared=shared)
    assert [trade["quantity"] for trade in walk.trades] == [100, 99]


def test_it_takes_a_place_and_money_of_the_section_while_it_is_open():
    shared = simulate.Shared(20_000, 1, None)
    walk = walked(keeping_setup(), first_day(), shared=shared, finish=False)
    assert (len(walk.open), list(walk.kept)) == (0, ["AAA"])
    assert shared.is_full()
    assert shared.free() == pytest.approx(20_000 - 10_200)


def test_what_it_loses_counts_towards_the_loss_limit_of_all_setups():
    shared = simulate.Shared(20_000, 1, 500)
    walk = walked(keeping_setup(), first_day(), {1: lambda _at: 98}, shared=shared, finish=False)
    # 400 rupees down and 10 in charges is within the limit, and 5 rupees a share is not.
    assert walk.ended == {}
    walk = walked(
        keeping_setup(stop_pct=10),
        first_day(),
        {1: lambda _at: 97},
        shared=simulate.Shared(20_000, 1, 500),
        finish=False,
    )
    assert walk.ended == {NUMBER + 1: "total"}
    assert list(walk.kept) == ["AAA"]


def test_a_replay_tells_both_sides_of_it():
    walk = walked(keeping_setup(), first_day(), {1: lambda _at: 113})
    days = replay.story({"A": walk}, {}, [NUMBER, NUMBER + 1])
    told = [[(e["kind"], e["price"]) for e in day["events"]] for day in days]
    assert told == [
        [("opened", 100), ("closed", 102), ("opened", 102)],
        [("closed", 113)],
    ]


def test_a_trade_that_opens_and_closes_in_one_minute_is_told_in_that_order():
    walk = walked(keeping_setup(), first_day())
    walk.trades[0]["exits"][-1]["time"] = walk.trades[0]["entry_time"]
    (day,) = replay.story({"A": walk}, {}, [NUMBER])
    assert [(e["kind"], e["price"]) for e in day["events"]][:2] == [
        ("opened", 100),
        ("closed", 102),
    ]
    assert all("just_opened" not in event for event in day["events"])


@pytest.mark.parametrize("at", ["09:15", "15:10", "15:20"])
def test_it_must_be_decided_between_the_first_entry_and_the_close(at):
    setup = starting_setup("opening_range", "stock")
    setup["times"]["square_off"] = "15:10"
    setup["exits"]["keep"].update(on=True, at=at)
    with pytest.raises(SetupError, match="Keep a winning trade"):
        parse_setup(setup, "stock")


def test_a_setup_saved_before_this_has_it_off():
    old = starting_setup("average_cross", "stock")
    del old["exits"]["keep"]
    assert parse_setup(complete(old, "stock"), "stock")["exits"]["keep"]["on"] is False


@pytest.mark.parametrize("kind", ["option", "swing"])
def test_options_and_swing_setups_have_no_such_setting(kind):
    assert "keep" not in starting_setup("average_cross", kind)["exits"]


def test_the_daily_trend_reads_only_enough_finished_days():
    days = [NUMBER - back for back in range(40, 0, -1)]
    rising = np.linspace(100, 140, len(days))

    def daily(values: Any) -> Candles:
        return Candles(
            time=np.array(days) * 86_400 - 19_800 + 555 * 60,
            open=values,
            high=values + 1,
            low=values - 1,
            close=values,
            volume=values,
            minutes=375,
        )

    assert keeping.daily_up(daily(rising)) is True
    assert keeping.daily_up(daily(rising[::-1])) is False
    short = daily(rising)
    few = Candles(minutes=375, **{n: getattr(short, n)[:29] for n in _PARTS})
    assert keeping.daily_up(few) is None


_PARTS = ("time", "open", "high", "low", "close", "volume")
