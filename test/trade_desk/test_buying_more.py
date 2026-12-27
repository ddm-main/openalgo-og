"""A running setup buying more of a trade that is winning, against the made-up broker."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words

from database import trade_desk_db as store
from services.risk import Side
from services.trade_desk import contracts, market

NIFTY = ("NIFTY", "NSE_INDEX")
CALL = ("NIFTY24DEC2625000CE", "NFO")


def adding(kind: str = "stock", **changes: Any) -> dict[str, Any]:
    setup = plain(kind)
    setup["exits"]["target"]["on"] = False
    setup["exits"]["add"].update(on=True, **changes)
    return setup


def begin(world: World, setup: dict[str, Any], side: Side = Side.BUY) -> int:
    """100 shares open at 100 with a stop loss 1 rupee away."""
    run_id = start(world, setup)
    world.price(100)
    world.signal(run_id, side, 100)
    world.step()
    world.step()
    assert trades()[0]["status"] == "open"
    return run_id


def agree(world: World, run_id: int, price: float, *, steps: int = 2, **changes: Any) -> None:
    """A candle closes at a price with the entry rules still agreeing."""
    world.price(price)
    world.signal(run_id, None, price, **{"still_buy": True, **changes})
    for _ in range(steps):
        world.step()


def test_a_winning_trade_is_added_to_with_one_average_and_one_stop(world):
    run_id = begin(world, adding())
    agree(world, run_id, 101)
    (trade,) = trades()
    assert world.sent() == [("BUY", 100), ("BUY", 50)]
    assert (trade["held"], trade["quantity"]) == (150, 150)
    assert trade["entry_price"] == pytest.approx(100.3333, abs=1e-4)
    assert trade["state"]["risk"]["stop_price"] == pytest.approx(100)
    said = world.told[-1]
    assert said.startswith("Bought 50 more SBIN at 101.00 (5,050 rupees) because the trade is winn")
    assert said.endswith("Now 150 at an average of 100.33. Stop loss 100.00, 50 rupees at risk.")
    run = store.get_run(run_id)
    assert run is not None
    assert run["state"]["trades"] == 1


def test_all_of_it_closes_together(world):
    run_id = begin(world, adding())
    agree(world, run_id, 101)
    world.price(99.6)
    world.step()
    world.step()
    (trade,) = trades()
    assert world.sent()[-1] == ("SELL", 150)
    assert (trade["status"], trade["exit_reason"]) == ("closed", "stop")
    assert trade["gross"] == pytest.approx((99.6 - 100) * 100 + (99.6 - 101) * 50)
    assert not +world.held


def test_a_sell_is_added_to_by_selling_more(world):
    run_id = begin(world, adding(), Side.SELL)
    agree(world, run_id, 99, still_buy=False, still_sell=True)
    assert world.sent() == [("SELL", 100), ("SELL", 50)]
    assert trades()[0]["state"]["risk"]["stop_price"] == pytest.approx(100)


@pytest.mark.parametrize(
    ("price", "changes"),
    [
        (100.9, {}),
        (99.5, {}),
        (101, {"still_buy": False}),
        (101, {"still_buy": False, "still_sell": True}),
    ],
)
def test_nothing_is_added_unless_it_is_winning_and_the_rules_agree(world, price, changes):
    run_id = begin(world, adding())
    agree(world, run_id, price, **changes)
    assert world.sent() == [("BUY", 100)]


def test_nothing_is_added_when_it_is_off(world):
    run_id = begin(world, plain())
    agree(world, run_id, 101)
    assert world.sent() == [("BUY", 100)]


def test_each_buy_needs_a_further_gain_and_the_count_is_kept(world):
    run_id = begin(world, adding(times=2))
    agree(world, run_id, 101)
    agree(world, run_id, 101.5)
    assert len(world.sent()) == 2
    agree(world, run_id, 102)
    agree(world, run_id, 104)
    assert world.sent() == [("BUY", 100), ("BUY", 50), ("BUY", 50)]


def test_nothing_is_added_once_the_day_is_over_or_the_trade_is_closing(world):
    setup = adding()
    setup["limits"]["profit"].update(on=True, rupees=50)
    run_id = begin(world, setup)
    agree(world, run_id, 101)
    assert world.sent() == [("BUY", 100)]
    store.ask_change(USER, trades()[0]["id"], close_asked=True)
    agree(world, run_id, 102)
    assert world.sent() == [("BUY", 100), ("SELL", 100)]


def test_no_room_in_the_money_is_said_once(world):
    setup = adding()
    setup["quantity"]["most_in_one_pct"] = 1
    run_id = begin(world, setup)
    agree(world, run_id, 101)
    agree(world, run_id, 102)
    assert world.sent() == [("BUY", 100)]
    assert sum("leaves no room to buy more" in line for line in words()) == 1


def test_a_refused_order_leaves_the_trade_as_it_was_and_is_not_repeated_at_once(world):
    run_id = begin(world, adding())
    world.refuse.add("MARKET")
    agree(world, run_id, 101)
    world.refuse.clear()
    agree(world, run_id, 101)
    (trade,) = trades()
    assert (trade["held"], trade["status"]) == (100, "open")
    assert world.sent() == [("BUY", 100)]
    assert any("order to buy more SBIN was refused: No margin." in line for line in world.alerts)


def test_the_stop_order_at_the_exchange_follows_to_the_larger_quantity(world):
    setup = adding()
    setup["exits"]["exchange_stop"].update(on=True, beyond_pct=0)
    run_id = begin(world, setup)
    world.step()
    assert world.sent("SL-M") == [("SELL", 100)]
    agree(world, run_id, 101)
    for _ in range(3):
        world.step()
    stops = [order for order in world.orders.values() if order["pricetype"] == "SL-M"]
    assert [(int(order["quantity"]), order["status"]) for order in stops] == [
        (100, "cancelled"),
        (150, "open"),
    ]


# --- Orders that do not fill at once --------------------------------------------------


@pytest.fixture
def slow(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """A broker that leaves an order to buy more waiting."""
    fill = world.fill

    def wait(name: str, *args: Any, **values: Any) -> None:
        order = world.orders[name]
        if args or values or (order["action"], int(order["quantity"])) != ("BUY", 50):
            fill(name, *args, **values)

    monkeypatch.setattr(world, "fill", wait)
    return world


def test_the_stop_loss_is_watched_while_more_is_being_bought(slow):
    run_id = begin(slow, adding())
    agree(slow, run_id, 101)
    slow.price(98.9)
    slow.step()
    slow.step()
    (trade,) = trades()
    assert slow.orders["O2"]["status"] == "cancelled"
    assert (trade["status"], trade["exit_reason"]) == ("closed", "stop")
    assert not +slow.held


def test_an_order_that_never_fills_is_cancelled_and_the_trade_carries_on(slow):
    run_id = begin(slow, adding())
    agree(slow, run_id, 101)
    slow.step(31)
    slow.step()
    (trade,) = trades()
    assert slow.orders["O2"]["status"] == "cancelled"
    assert (trade["status"], trade["held"]) == ("open", 100)


@pytest.mark.parametrize("fills", [True, False])
def test_what_fills_after_the_rest_was_stopped_out_is_closed_too(slow, fills):
    setup = adding()
    setup["exits"]["exchange_stop"].update(on=True, beyond_pct=0)
    run_id = begin(slow, setup)
    slow.step()
    agree(slow, run_id, 101, steps=1)
    stop = next(name for name, order in slow.orders.items() if order["pricetype"] == "SL-M")
    more = list(slow.orders)[-1]
    # The stop order at the exchange closes the first 100 while the 50 are still waiting.
    slow.fill(stop, 100, 99)
    slow.step()
    (trade,) = trades()
    assert (trade["status"], trade["held"]) == ("open", 0)
    if fills:
        slow.fill(more, 50, 99)
    else:
        slow.orders[more]["status"] = "cancelled"
    for _ in range(3):
        slow.step()
    (trade,) = trades()
    assert (trade["status"], trade["exit_reason"]) == ("closed", "stop")
    assert not +slow.held


@pytest.mark.parametrize("arrives", [True, False])
def test_an_unanswered_order_is_settled_by_what_the_broker_holds(world, arrives):
    run_id = begin(world, adding())
    world.silent.add("MARKET")
    world.silent_arrives = arrives
    agree(world, run_id, 101, steps=1)
    assert trades()[0]["status"] == "check"
    world.silent.clear()
    world.step(16)
    (trade,) = trades()
    assert (trade["status"], trade["held"]) == ("open", 150 if arrives else 100)


@pytest.mark.parametrize("readable", [True, False])
def test_the_traders_answer_counts_what_the_broker_shows(world, readable):
    run_id = begin(world, adding())
    world.silent.add("MARKET")
    world.silent_arrives = True
    agree(world, run_id, 101, steps=1)
    store.ask_change(USER, trades()[0]["id"], change_asked={"held": True})
    world.positions_readable = readable
    world.step()
    (trade,) = trades()
    assert (trade["status"], trade["held"]) == ("open", 150 if readable else 100)
    assert any("are not counted in this trade" in line for line in world.alerts) is not readable


def test_new_shares_the_broker_does_not_show_yet_are_still_sold(world):
    run_id = begin(world, adding())
    world.step(120)
    agree(world, run_id, 101)
    world.held[SBIN] -= 50
    world.price(99)
    world.step()
    assert world.sent()[-1] == ("SELL", 150)


# --- Options ------------------------------------------------------------------------------


@pytest.mark.parametrize(("until", "bought"), [("15:00", 2), ("10:00", 1)])
def test_more_lots_of_the_same_option_are_bought_unless_it_is_late_on_expiry_day(
    world, monkeypatch, until, bought
):
    world.price(25_010, NIFTY)
    world.price(150, CALL)
    monkeypatch.setattr(contracts, "expiries", lambda _index, _today: [date(2026, 12, 24)])
    for module in (contracts, market):
        monkeypatch.setattr(module, "contract", lambda _instrument: (0.05, 75))
    monkeypatch.setattr(contracts, "prices", market.prices)
    monkeypatch.setattr(
        "services.option_symbol_service.get_available_strikes", lambda *_args: [25_000.0]
    )
    setup = adding("option")
    setup["exits"]["stop"]["value"] = 20
    setup["entry"]["spread_pct"] = 0
    setup["option"]["last_entry_expiry"] = until
    run_id = start(world, setup, "option")
    world.signal(run_id, Side.BUY, 25_010, instrument=NIFTY)
    world.step()
    world.step()
    world.step(60)
    world.price(180, CALL)
    world.signal(run_id, None, 25_100, instrument=NIFTY, still_buy=True)
    world.step()
    world.step()
    assert world.sent() == [("BUY", 75)] * bought
    if bought == 2:  # noqa: PLR2004 - the first buy and one more
        (trade,) = trades()
        assert trade["entry_price"] == pytest.approx(165)
        # 30 rupees behind the price, which is also all the first risk allows on 150.
        assert trade["state"]["risk"]["stop_price"] == pytest.approx(150)
