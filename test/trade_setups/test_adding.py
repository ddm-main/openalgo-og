"""Buying more in a winning trade: the rule itself, and how a past test applies it."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest

from services.risk import PositionRisk, Side
from services.risk.adding import after_adding, has_gained
from services.stock_filter.clock import IST
from services.trade_setups import replay, simulate
from services.trade_setups.rules import Candles
from services.trade_setups.settings import SetupError, complete, parse_setup, starting_setup

DAY = date(2026, 12, 24)
NUMBER = (DAY - date(1970, 1, 1)).days


# --- The rule ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "stop", "price", "average", "new_stop"),
    [(Side.BUY, 198, 202, 200.6667, 200), (Side.SELL, 202, 198, 199.3333, 200)],
)
def test_the_stop_follows_the_new_buy_by_the_first_distance(side, stop, price, average, new_stop):
    risk = PositionRisk(side=side, entry_price=200, stop_price=stop, initial_stop_price=stop)
    grown = after_adding(risk, 100, price, 50, distance=2, most_lost=200)
    assert grown.entry_price == pytest.approx(average, abs=1e-4)
    assert grown.stop_price == pytest.approx(new_stop, abs=1e-4)
    assert grown.initial_stop_price == grown.stop_price
    assert grown.quantity == 150


@pytest.mark.parametrize(("side", "way"), [(Side.BUY, 1), (Side.SELL, -1)])
def test_all_of_it_never_risks_more_than_the_first_buy(side, way):
    stop = 100 - way
    risk = PositionRisk(side=side, entry_price=100, stop_price=stop, initial_stop_price=stop)
    # 100 more after a small gain: 1 rupee behind it would risk 175 on all 200.
    grown = after_adding(risk, 100, 100 + way * 0.25, 100, distance=1, most_lost=100)
    assert grown.entry_price == pytest.approx(100 + way * 0.125)
    assert grown.stop_price == pytest.approx(100 - way * 0.375)


def test_a_stop_that_already_protects_more_stays():
    risk = PositionRisk(side=Side.BUY, entry_price=100, stop_price=100.5, initial_stop_price=99)
    grown = after_adding(risk, 100, 101, 50, distance=1, most_lost=100)
    assert (grown.stop_price, grown.initial_stop_price) == (100.5, 99)


@pytest.mark.parametrize(
    ("side", "price", "gained"),
    [
        (Side.BUY, 101, True),
        (Side.BUY, 100.99, False),
        (Side.BUY, 99, False),
        (Side.SELL, 99, True),
        (Side.SELL, 101, False),
        (Side.BUY, float("nan"), False),
    ],
)
def test_only_a_trade_that_gained_the_distance_counts(side, price, gained):
    assert has_gained(PositionRisk(side=side, entry_price=100), 100, price, 1) is gained


def test_no_distance_never_counts():
    assert not has_gained(PositionRisk(side=Side.BUY, entry_price=100), 100, 105, 0)


# --- The setting ------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["stock", "option", "swing"])
def test_a_setup_saved_before_this_has_it_off(kind):
    old = starting_setup("average_cross", kind)
    if kind != "option":
        old["entry"].update(stocks="chosen", symbols="SBIN")
    del old["exits"]["add"]
    assert parse_setup(complete(old, kind), kind)["exits"]["add"]["on"] is False


@pytest.mark.parametrize("changes", [{"times": 0}, {"times": 11}, {"after": 0}, {"share_pct": 101}])
def test_values_that_would_average_down_or_grow_without_end_are_refused(changes):
    setup = starting_setup("average_cross", "stock")
    setup["exits"]["add"].update(changes)
    with pytest.raises(SetupError):
        parse_setup(setup, "stock")


# --- The past test ------------------------------------------------------------------


def adding_setup(**changes: Any) -> dict[str, Any]:
    """100 shares with a 1 rupee stop, bought when the first 15 minutes' high is passed."""
    setup = starting_setup("opening_range", "stock")
    setup["entry"]["near_limit_pct"] = 0
    setup["entry"].update(confirmations=[], with_nifty=False, most_run_pct=0, most_late_pct=0)
    for name in ("trail", "partial", "to_entry", "opposite", "time_limit", "target"):
        setup["exits"][name]["on"] = False
    setup["exits"]["stop"].update(type="points", value=1)
    setup["exits"]["add"].update(on=True, **changes)
    setup["quantity"].update(method="fixed", shares=100, capital=1_000_000, most_in_one_pct=100)
    return setup


def candles(prices: list[float], closes: dict[int, float] | None = None) -> Candles:
    """5-minute candles that open and close at one price each, but for the closes given."""
    opens = int(datetime(DAY.year, DAY.month, DAY.day, 9, 15, tzinfo=IST).timestamp())
    values = np.array(prices, dtype=float)
    ends = values.copy()
    for at, close in (closes or {}).items():
        ends[at] = close
    return Candles(
        time=opens + np.arange(len(prices)) * 300,
        open=values,
        high=np.maximum(values, ends),
        low=np.minimum(values, ends),
        close=ends,
        volume=np.full(len(prices), 100.0),
        minutes=5,
    )


def walked(
    setup: dict[str, Any],
    prices: list[float],
    closes: dict[int, float] | None = None,
    **shared: Any,
) -> simulate.Walk:
    setup = parse_setup(setup, "stock")
    stock = simulate.for_days(setup, candles(prices, closes), {NUMBER})
    limit = simulate.Shared(**shared) if shared else None
    walk = simulate.Walk(setup, {"AAA": stock}, lambda _action, _value: 1.0, 0, shared=limit)
    walk.day(NUMBER, [simulate.Watched("AAA", "both", 0)])
    return walk


#: The range is 99 to 99, the break is at 100, and entry comes at the next opening price.
START = [99.0, 99.0, 99.0, 100.0, 100.0]


def test_more_is_bought_as_the_trade_gains_and_all_of_it_closes_together():
    walk = walked(adding_setup(), [*START, 101, 101, 102, 102, 103, 103, 103, 90])
    (trade,) = walk.trades
    assert [(buy["price"], buy["quantity"]) for buy in trade["more"]] == [(101, 50), (102, 50)]
    assert (trade["first_price"], trade["quantity"]) == (100, 200)
    assert trade["entry_price"] == pytest.approx(100.75)
    assert [part["quantity"] for part in trade["exits"]] == [200]
    # One charge for each buy and one for the exit.
    assert trade["charges"] == 4
    assert walk.state.trades == 1


def test_all_of_it_closes_at_the_stop_that_followed_the_added_buy():
    small = [101 - step / 20 for step in range(1, 40)]
    walk = walked(adding_setup(times=1), [*START, 101, 101, *small])
    (trade,) = walk.trades
    assert trade["quantity"] == 150
    assert trade["exits"][0]["reason"] == "stop"
    assert trade["exits"][0]["price"] == pytest.approx(100, abs=0.01)
    assert trade["gross"] == pytest.approx(-50, abs=2)


def test_nothing_is_added_to_a_trade_that_is_losing_or_only_a_little_up():
    walk = walked(adding_setup(), [*START, 99.5, 99.5, 100.9, 100.9, 100.9])
    assert walk.trades[0]["more"] == []


def test_nothing_is_added_when_the_gain_is_gone_at_the_next_price():
    walk = walked(adding_setup(), [*START, 100.5, 100.5, 100.5], closes={5: 101})
    assert walk.trades[0]["more"] == []


def test_nothing_is_added_after_the_last_entry_time():
    setup = adding_setup()
    setup["times"]["last_entry"] = "09:35"
    walk = walked(setup, [*START, 101, 101, 101])
    assert walk.trades[0]["more"] == []


def test_nothing_is_added_once_part_of_it_was_sold():
    setup = adding_setup()
    setup["exits"]["partial"].update(on=True, parts=[{"at_pct": 0.5, "share_pct": 50}])
    walk = walked(setup, [*START, 101, 101, 102, 102])
    assert [part["quantity"] for part in walk.trades[0]["exits"]] == [50, 50]
    assert walk.trades[0]["more"] == []


@pytest.mark.parametrize("by", ["one stock", "section"])
def test_the_money_allowed_limits_what_is_added_and_is_said_once(by):
    setup = adding_setup()
    shared: dict[str, Any] = {}
    if by == "one stock":
        setup["quantity"].update(most_in_one_pct=1.2)
    else:
        shared = {"money": 12_000, "most_open": 5, "loss": None}
    prices = [*START, 101, 101, 102, 102, 103, 103, 103]
    walk = walked(setup, prices, **shared)
    assert [buy["quantity"] for buy in walk.trades[0]["more"]] == [19]
    assert [skip["reason"] for skip in walk.skipped] == ["no_money_to_add"]


def test_a_replay_tells_the_first_buy_and_each_one_after_it():
    # The last buy and the stop loss come in one minute, and are told in that order.
    walk = walked(adding_setup(times=1), [*START, 100.5, 101, 99.5], closes={6: 99.5})
    (day,) = replay.story({"A": walk}, {}, [NUMBER])
    told = [
        (event["kind"], event["price"], event["quantity"])
        for event in day["events"]
        if event["kind"] != "watching"
    ]
    assert told == [("opened", 100, 100), ("more", 101, 50), ("closed", 100, 150)]


def test_a_swing_trade_is_added_to_at_the_next_days_opening_price():
    setup = starting_setup("average_cross", "swing")
    setup["entry"].update(confirmations=[], most_run_pct=0, most_late_pct=0, order="market")
    setup["entry"].update(stocks="chosen", symbols="AAA")
    setup["entry"]["trigger"]["values"].update(fast=2, slow=3)
    for name in ("trail", "partial", "to_entry", "opposite", "time_limit", "target"):
        setup["exits"][name]["on"] = False
    setup["exits"]["stop"].update(type="points", value=1)
    setup["exits"]["add"].update(on=True, times=1)
    setup["quantity"].update(method="fixed", shares=100, capital=1_000_000, most_in_one_pct=100)
    setup = parse_setup(setup, "swing")
    values = np.array([100.0, 99, 98, 97, 96, 100, 101, 102, 103, 104])
    days = [DAY + timedelta(days=at - 9) for at in range(10)]
    times = [int(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).timestamp()) for d in days]
    base = Candles(
        time=np.array(times),
        open=values,
        high=values,
        low=values,
        close=values,
        volume=np.full(10, 100.0),
        minutes=1440,
    )
    stock = simulate.for_days(setup, base, None)
    walk = simulate.Walk(setup, {"AAA": stock}, lambda _action, _value: 1.0, 0)
    for day in days:
        walk.day((day - date(1970, 1, 1)).days, [simulate.Watched("AAA", "both", 0)])
    walk.finish(NUMBER)
    (trade,) = walk.trades
    assert trade["first_price"] == 101
    assert [(buy["time"], buy["price"], buy["quantity"]) for buy in trade["more"]] == [
        (times[7], 102, 50)
    ]
