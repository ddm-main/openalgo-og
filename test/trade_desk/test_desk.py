"""Running setups against a made-up broker: every way a trade opens, is managed and closes."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words

from database import trade_desk_db as store
from services.risk import Side
from services.strategy_module import order_dispatch
from services.strategy_module.order_dispatch import DispatchResult
from services.trade_desk import settings, signals
from services.trade_desk.market import Price

BUY, SELL = Side.BUY, Side.SELL


def begin(world: World, setup: dict[str, Any] | None = None, side: Side = BUY, **run: Any) -> int:
    """A running setup with one trade open at 100."""
    run_id = start(world, plain() if setup is None else setup, **run)
    world.signal(run_id, side, 100)
    world.step()
    world.step()
    assert trades()[0]["status"] == "open"
    return run_id


def state_of(run_id: int) -> dict[str, Any]:
    run = store.get_run(run_id)
    assert run is not None
    return dict(run["state"])


# --- Opening -----------------------------------------------------------------


def test_a_signal_becomes_a_trade_with_its_stop_and_target(world):
    begin(world)
    trade = trades()[0]
    assert world.sent() == [("BUY", 100)]
    assert (trade["held"], trade["entry_price"]) == (100, 100)
    assert trade["state"]["risk"]["stop_price"] == pytest.approx(99)
    assert trade["state"]["risk"]["target_price"] == pytest.approx(102)


def test_the_price_paid_decides_the_stop(world):
    run_id = start(world, plain())
    world.signal(run_id, BUY, 100)
    world.price(100.5)
    world.step()
    world.step()
    assert trades()[0]["state"]["risk"]["stop_price"] == pytest.approx(100.5 * 0.99)


def test_a_sell_signal_sells_first(world):
    begin(world, side=SELL)
    assert world.sent() == [("SELL", 100)]
    assert trades()[0]["state"]["risk"]["stop_price"] == pytest.approx(101)


def test_one_setup_holds_a_stock_once(world):
    run_id = begin(world)
    world.signal(run_id, BUY, 100)
    world.step()
    assert len(world.sent()) == 1


def test_two_signals_in_one_pass_open_one_trade(world):
    run_id = start(world, plain())
    world.signal(run_id, BUY, 100)
    world.signal(run_id, BUY, 100)
    world.step()
    assert world.sent() == [("BUY", 100)]
    assert any("already has a trade in it" in text for text in words())


def test_a_fill_without_its_price_is_waited_for(world):
    run_id = start(world, plain())
    world.signal(run_id, BUY, 100)
    world.step()
    world.orders["O1"]["average"] = 0
    world.step()
    assert trades()[0]["status"] == "opening"
    world.orders["O1"]["average"] = 100.2
    world.step()
    assert (trades()[0]["status"], trades()[0]["entry_price"]) == ("open", 100.2)


@pytest.mark.parametrize(
    ("change", "price", "said"),
    [
        ({"most_late_pct": 1}, Price(101.5, 101.4, 101.6, 100), "run too far"),
        ({"spread_pct": 0.2}, Price(100, 99, 101, 100), "apart"),
        ({"spread_pct": 0.2}, Price(100), "no buyer and seller prices"),
    ],
)
def test_a_price_that_fails_a_check_is_not_traded(world, change, price, said):
    setup = plain()
    setup["entry"].update(change)
    run_id = start(world, setup)
    world.prices[SBIN] = price
    world.signal(run_id, BUY, 100)
    world.step()
    assert world.sent() == []
    assert said in words()[-1]


def test_a_signal_without_a_live_price_is_not_traded(world):
    run_id = start(world, plain())
    world.prices.clear()
    world.signal(run_id, BUY, 100)
    world.step()
    assert world.sent() == []


def test_an_old_signal_is_not_traded(world):
    run_id = start(world, plain())
    world.signal(run_id, BUY, 100, until=world.now.replace(tzinfo=None))
    world.step()
    assert world.sent() == []
    assert "too old" in words()[-1]


def test_a_refused_entry_does_not_count_and_is_told(world):
    run_id = start(world, plain())
    world.refuse = {"MARKET"}
    world.signal(run_id, BUY, 100)
    world.step()
    assert trades()[0]["status"] == "missed"
    assert (state_of(run_id)["trades"], state_of(run_id)["open_trades"]) == (0, 0)
    assert "No margin." in world.alerts[-1]


def limit_setup() -> dict[str, Any]:
    setup = plain()
    setup["entry"].update(order="limit", limit_pct=0.1, cancel_minutes=2)
    return setup


def test_a_limit_order_not_filled_in_time_is_cancelled(world):
    run_id = start(world, limit_setup())
    world.signal(run_id, BUY, 100)
    world.step()
    assert world.orders["O1"]["price"] == "100.1" or float(world.orders["O1"]["price"]) == 100.1
    world.step(60)
    assert trades()[0]["status"] == "opening"
    world.step(61)
    world.step()
    assert world.orders["O1"]["status"] == "cancelled"
    assert trades()[0]["status"] == "missed"
    assert state_of(run_id)["trades"] == 0


def test_a_partly_filled_limit_order_is_cut_short_and_managed(world):
    run_id = start(world, limit_setup())
    world.signal(run_id, BUY, 100)
    world.step()
    world.fill("O1", 40)
    world.step()
    world.step()
    trade = trades()[0]
    assert (trade["status"], trade["held"]) == ("open", 40)
    world.price(98.9)
    world.step()
    assert world.sent()[-1] == ("SELL", 40)


# --- Closing --------------------------------------------------------------------


@pytest.mark.parametrize(("price", "reason"), [(98.9, "stop"), (102.1, "target")])
def test_the_stop_and_the_target_close_a_trade(world, price, reason):
    run_id = begin(world)
    world.price(price)
    world.step()
    world.step()
    trade = trades()[0]
    assert world.sent() == [("BUY", 100), ("SELL", 100)]
    assert (trade["status"], trade["exit_reason"]) == ("closed", reason)
    # Two orders at the made-up charge of one rupee each.
    assert trade["gross"] - trade["charges"] == pytest.approx((price - 100) * 100 - 2)
    assert state_of(run_id)["realized"] == pytest.approx((price - 100) * 100 - 2)
    assert world.held[SBIN] == 0


def test_a_price_between_them_closes_nothing(world):
    begin(world)
    world.price(100.9)
    world.step()
    assert len(world.sent()) == 1


def test_an_exit_is_sent_once_while_it_waits(world, monkeypatch):
    begin(world)
    fill = world.fill
    monkeypatch.setattr(world, "fill", lambda _name: None)
    world.price(98)
    for _ in range(5):
        world.step()
    assert world.sent() == [("BUY", 100), ("SELL", 100)]
    fill("O2")
    world.step()
    assert trades()[0]["status"] == "closed"


def test_a_refused_exit_is_tried_again_and_told_once(world):
    begin(world)
    world.refuse = {"MARKET"}
    world.price(98)
    for _ in range(12):
        world.step()
    exits = store.orders_of([trades()[0]["id"]], "refused")
    assert 2 <= len(exits) <= 3
    assert len(world.alerts) == 1
    assert trades()[0]["status"] == "open"
    world.refuse = set()
    # The decision to close stands even when the price comes back.
    world.price(101)
    world.step(16)
    world.step()
    assert trades()[0]["status"] == "closed"


def test_part_is_closed_and_the_rest_goes_on_with_its_stop_at_the_entry(world):
    setup = plain()
    setup["exits"]["target"]["value"] = 5
    setup["exits"]["partial"].update(
        on=True, stop_to_entry=True, parts=[{"at_pct": 1, "share_pct": 50}]
    )
    begin(world, setup)
    world.price(101.1)
    world.step()
    world.step()
    trade = trades()[0]
    assert (trade["held"], trade["state"]["quantity"], trade["state"]["parts"]) == (50, 50, [])
    assert trade["state"]["risk"]["stop_price"] == pytest.approx(100)
    world.price(99.9)
    world.step()
    world.step()
    assert world.sent()[-2:] == [("SELL", 50), ("SELL", 50)]
    assert trades()[0]["status"] == "closed"


def test_an_opposite_signal_closes_the_trade(world):
    setup = plain()
    setup["exits"]["opposite"]["on"] = True
    run_id = begin(world, setup)
    world.signal(run_id, SELL, 100, against_buy=True)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "opposite"
    assert len(trades()) == 1


def test_every_trade_closes_at_the_closing_time(world):
    begin(world)
    world.step(5 * 3600 + 9 * 60)
    assert len(world.sent()) == 1
    world.step(60)
    world.step()
    assert trades()[0]["exit_reason"] == "square_off"


def test_closing_by_hand(world):
    begin(world)
    store.ask_change(USER, trades()[0]["id"], close_asked=True)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "by_hand"


def test_stopping_a_setup_closes_its_trades_and_then_ends_it(world):
    run_id = begin(world)
    assert store.ask_stop(USER, run_id)
    assert not store.ask_stop(USER, run_id)
    world.step()
    run = store.get_run(run_id)
    assert run is not None and run["status"] == "stopping"
    world.step()
    run = store.get_run(run_id)
    assert run is not None and run["status"] == "off"
    assert world.held[SBIN] == 0


def test_a_stopped_setup_opens_nothing(world):
    run_id = start(world, plain())
    store.ask_stop(USER, run_id)
    world.signal(run_id, BUY, 100)
    world.step()
    assert world.sent() == []


def test_a_new_stop_and_target_are_used(world):
    begin(world)
    trade_id = trades()[0]["id"]
    store.ask_change(USER, trade_id, change_asked={"stop": 99.8, "target": 103})
    world.step()
    world.price(99.7)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "stop"


def test_a_stop_the_price_has_passed_is_not_used(world):
    begin(world)
    store.ask_change(USER, trades()[0]["id"], change_asked={"stop": 100.5, "target": None})
    world.step()
    assert trades()[0]["state"]["risk"]["stop_price"] == pytest.approx(99)
    assert "too late" in world.alerts[-1]


def test_changing_the_setup_does_not_change_an_open_trade(world):
    from database import trade_setups_db

    run_id = begin(world)
    run = store.get_run(run_id)
    assert run is not None
    wider = plain()
    wider["exits"]["stop"]["value"] = 10
    trade_setups_db.save_setup(
        USER, "stock", run["name"], wider, world.now.replace(tzinfo=None), run["setup_id"]
    )
    world.price(98.9)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "stop"


def test_a_trade_left_from_an_earlier_day_closes_in_the_morning(world):
    begin(world)
    world.now = world.now.replace(day=28, hour=9, minute=16)
    world.step()
    world.step()
    assert world.sent() == [("BUY", 100), ("SELL", 100)]
    assert trades()[0]["exit_reason"] == "square_off"


# --- What the account really holds ---------------------------------------------------


def test_a_position_closed_elsewhere_is_not_sold_again(world):
    begin(world)
    world.held[SBIN] = 0
    world.price(98)
    world.step(61)
    assert world.sent() == [("BUY", 100)]
    assert trades()[0]["status"] == "closed"
    assert "outside this strategy" in world.alerts[-1]
    assert trades()[0]["exit_reason"] == "elsewhere"


def test_only_what_is_left_of_a_position_is_closed(world):
    begin(world)
    world.held[SBIN] = 30
    world.price(98)
    world.step(61)
    assert world.sent()[-1] == ("SELL", 30)


def test_an_exit_is_sent_when_the_positions_cannot_be_read(world):
    begin(world)
    world.positions_readable = False
    world.price(98)
    world.step(61)
    assert world.sent()[-1] == ("SELL", 100)


def test_two_setups_in_one_stock_each_close_their_own(world):
    begin(world)
    second = start(world, plain())
    world.signal(second, BUY, 100)
    world.step()
    world.step()
    store.ask_change(USER, trades()[0]["id"], close_asked=True)
    world.step(61)
    world.step()
    assert world.held[SBIN] == 100
    assert [trade["status"] for trade in trades()] == ["closed", "open"]


def test_a_setup_does_not_trade_against_another(world):
    begin(world)
    second = start(world, plain())
    world.signal(second, SELL, 100)
    world.step()
    assert world.sent() == [("BUY", 100)]
    assert "other side" in words()[-1]


# --- Orders without an answer, and restarts ----------------------------------------------


def test_an_unanswered_entry_that_arrived_is_managed(world):
    run_id = start(world, plain())
    world.silent, world.silent_arrives = {"MARKET"}, True
    world.signal(run_id, BUY, 100)
    world.step()
    assert trades()[0]["status"] == "check"
    world.silent = set()
    world.step(15)
    trade = trades()[0]
    assert (trade["status"], trade["held"]) == ("open", 100)
    assert store.orders_of([trade["id"]])[0]["status"] == "filled"


def test_an_unanswered_entry_that_never_arrived_is_let_go(world):
    run_id = start(world, plain())
    world.silent = {"MARKET"}
    world.signal(run_id, BUY, 100)
    world.step()
    world.step(15)
    assert trades()[0]["status"] == "missed"
    assert state_of(run_id)["trades"] == 0


def test_an_unanswered_exit_is_never_sent_twice_blindly(world):
    begin(world)
    world.silent, world.silent_arrives = {"MARKET"}, True
    world.price(98)
    world.step()
    world.silent = set()
    for _ in range(8):
        world.step()
    assert world.held[SBIN] == 0
    assert trades()[0]["status"] == "closed"


def test_an_unanswered_exit_is_told_as_unanswered_not_refused(world):
    begin(world)
    world.silent = {"MARKET"}
    world.price(98)
    world.step()
    assert "did not answer the order closing SBIN" in world.alerts[-1]
    assert trades()[0]["status"] == "check"


def test_an_order_a_restart_cut_off_is_never_sent_again(world):
    run_id = begin(world)
    trade = trades()[0]
    store.add_order(
        {
            "trade_id": trade["id"],
            "kind": "exit",
            "reason": "stop",
            "action": "SELL",
            "quantity": 100,
            "pricetype": "MARKET",
            "sent_at": world.now.replace(tzinfo=None),
        }
    )
    # The broker shows a position that is neither whole nor gone, so only the trader can say.
    world.held[SBIN] = 50
    world.price(98)
    world.step(15)
    assert world.sent() == [("BUY", 100)]
    assert trades()[0]["status"] == "check"
    store.ask_change(USER, trade["id"], change_asked={"held": False})
    world.step()
    assert trades()[0]["status"] == "closed"
    assert state_of(run_id)["open_trades"] == 0


def test_saying_a_trade_is_still_held_puts_it_back_under_its_stop(world):
    begin(world)
    trade_id = trades()[0]["id"]
    store.change_trade(trade_id, status="check")
    store.ask_change(USER, trade_id, change_asked={"held": True})
    world.price(98)
    world.step()
    world.step()
    assert trades()[0]["status"] == "closed"


# --- The stop order at the exchange -----------------------------------------------------------


def guarded() -> dict[str, Any]:
    setup = plain()
    setup["exits"]["exchange_stop"].update(on=True, beyond_pct=0.2)
    return setup


def test_a_stop_order_waits_beyond_the_stop_loss(world):
    begin(world, guarded())
    world.step()
    stop = world.orders["O2"]
    assert (stop["action"], int(stop["quantity"]), stop["pricetype"]) == ("SELL", 100, "SL-M")
    assert float(stop["trigger_price"]) == pytest.approx(98.8)
    world.step()
    assert len(world.sent("SL-M")) == 1


def test_the_stop_order_is_taken_back_before_the_trade_closes(world):
    begin(world, guarded())
    world.step()
    world.price(98.9)
    world.step()
    assert world.orders["O2"]["status"] == "cancelled"
    assert world.sent() == [("BUY", 100), ("SELL", 100)]
    world.step()
    assert world.held[SBIN] == 0


def test_a_trade_is_not_closed_while_its_stop_order_may_still_fill(world, monkeypatch):
    begin(world, guarded())
    world.step()
    monkeypatch.setattr(world.__class__, "cancel", lambda *_args, **_kwargs: None, raising=True)
    from services.strategy_module import order_dispatch

    monkeypatch.setattr(
        order_dispatch,
        "cancel_order",
        lambda **_kwargs: order_dispatch.DispatchResult(ok=False, error="Try later"),
    )
    world.price(98.9)
    world.step()
    assert world.sent() == [("BUY", 100)]


def test_a_filled_stop_order_closes_the_trade_once(world):
    begin(world, guarded())
    world.step()
    world.price(98.5)
    world.fill("O2")
    world.step()
    assert world.sent() == [("BUY", 100)]
    assert (trades()[0]["status"], trades()[0]["exit_reason"]) == ("closed", "stop")
    assert world.held[SBIN] == 0


def test_the_stop_order_follows_a_stop_that_moved(world):
    begin(world, guarded())
    world.step()
    store.ask_change(USER, trades()[0]["id"], change_asked={"stop": 99.7, "target": None})
    world.step(61)
    world.step()
    world.step()
    assert world.orders["O2"]["status"] == "cancelled"
    assert float(world.orders["O3"]["trigger_price"]) == pytest.approx(99.5, abs=0.051)


@pytest.mark.parametrize(
    ("side", "stop", "trigger"), [(Side.BUY, 97.0, 96.8), (Side.SELL, 103.0, 103.25)]
)
def test_the_stop_order_moves_at_once_when_the_trader_widens_the_stop(world, side, stop, trigger):
    begin(world, guarded(), side)
    world.step()
    store.ask_change(USER, trades()[0]["id"], change_asked={"stop": stop, "target": None})
    for _pass in range(4):
        world.step()
    assert world.orders["O2"]["status"] == "cancelled"
    assert world.orders["O3"]["status"] == "open"
    assert float(world.orders["O3"]["trigger_price"]) == pytest.approx(trigger)
    assert len(world.sent("SL-M")) == 2


def test_a_stop_order_that_fills_while_it_is_taken_back_is_the_only_exit(world, monkeypatch):
    begin(world, guarded())
    world.step()

    def too_late(*, broker_order_id: str, **_: Any) -> DispatchResult:
        world.fill(broker_order_id)
        return DispatchResult(ok=True, broker_order_id=broker_order_id)

    monkeypatch.setattr(order_dispatch, "cancel_order", too_late)
    world.price(98.7)
    world.step()
    world.step()
    assert world.sent() == [("BUY", 100)]
    assert world.held[SBIN] == 0
    assert trades()[0]["status"] == "closed"


# --- The day's limits ------------------------------------------------------------------------------


def lose(world: World, run_id: int, price: float = 98.9) -> None:
    world.price(100)
    world.signal(run_id, BUY, 100)
    world.step()
    world.step()
    world.price(price)
    world.step()
    world.step()


def test_three_stop_losses_end_the_day(world):
    setup = plain()
    setup["limits"]["stops"].update(on=True, count=3)
    run_id = start(world, setup)
    for _ in range(4):
        lose(world, run_id)
    assert len(trades()) == 3
    assert state_of(run_id)["ended"] == "stops"
    assert len([text for text in world.alerts if "No more new trades" in text]) == 1


def test_a_trailing_stop_above_the_entry_is_no_stop_loss_though_charges_took_more(world):
    setup = plain()
    setup["exits"]["trail"].update(on=True, type="smooth", start_pct=0.5, distance_pct=0.5)
    setup["limits"]["stops"].update(on=True, count=1)
    run_id = start(world, setup)
    world.price(100)
    world.signal(run_id, BUY, 100)
    world.step()
    world.step()
    world.price(100.6)
    world.step()
    world.price(100.01)
    world.step()
    world.step()
    (trade,) = trades()
    assert trade["exit_reason"] == "trailing_stop"
    assert trade["gross"] > 0 > trade["gross"] - trade["charges"]
    assert state_of(run_id)["ended"] is None


def test_a_new_day_starts_afresh_but_keeps_the_weeks_loss(world):
    setup = plain()
    setup["limits"]["stops"].update(on=True, count=1)
    run_id = start(world, setup)
    # From Thursday to the Friday of the same week.
    lose(world, run_id)
    assert state_of(run_id)["ended"] == "stops"
    world.now += timedelta(days=1)
    world.step()
    assert state_of(run_id)["ended"] is None
    assert state_of(run_id)["week_before"] == pytest.approx(-112)
    world.now += timedelta(days=3)
    world.step()
    assert state_of(run_id)["week_before"] == 0
    assert state_of(run_id)["month_before"] == pytest.approx(-112)
    world.now += timedelta(days=7)
    world.step()
    assert state_of(run_id)["month_before"] == 0


def test_a_months_loss_from_earlier_days_stops_new_trades(world):
    setup = plain()
    setup["limits"]["month"].update(on=True, by="rupees", rupees=100)
    run_id = start(world, setup)
    lose(world, run_id)
    assert state_of(run_id)["ended"] == "month"
    # The next week of the same month.
    world.now += timedelta(days=4)
    lose(world, run_id)
    assert len(trades()) == 1


def test_only_so_many_trades_open_on_one_side(world):
    setup = plain()
    setup["limits"]["same_side"].update(on=True, count=1)
    run_id = begin(world, setup)
    infy = ("INFY", "NSE")
    world.price(100, infy)
    world.signal(run_id, BUY, 100, instrument=infy)
    world.step()
    assert [row["symbol"] for row in trades()] == ["SBIN"]
    said = "Buy signal in INFY not traded: the most trades you allow on the same side"
    assert any(said in text for text in words())
    world.signal(run_id, SELL, 100, instrument=infy)
    world.step()
    assert sorted(row["symbol"] for row in trades()) == ["INFY", "SBIN"]


def test_a_signal_waits_for_the_trade_that_is_closing(world):
    setup = plain()
    setup["limits"]["open"].update(on=True, count=1)
    setup["exits"]["opposite"]["on"] = True
    run_id = begin(world, setup)
    infy = ("INFY", "NSE")
    world.price(100, infy)
    world.signal(run_id, None, 100, against_buy=True)
    world.signal(run_id, BUY, 100, instrument=infy)
    world.step()
    assert not any("INFY not traded" in text for text in words())
    world.step()
    world.step()
    assert {row["symbol"]: row["status"] for row in trades()} == {"SBIN": "closed", "INFY": "open"}


def test_a_signal_waiting_for_room_is_given_up_when_it_is_too_old(world):
    setup = plain()
    setup["limits"]["open"].update(on=True, count=1)
    setup["exits"]["opposite"]["on"] = True
    run_id = begin(world, setup)
    infy = ("INFY", "NSE")
    world.price(100, infy)
    world.refuse.add("MARKET")
    world.signal(run_id, None, 100, against_buy=True)
    world.signal(run_id, BUY, 100, instrument=infy)
    world.step()
    world.step(301)
    world.refuse.clear()
    for _ in range(3):
        world.step()
    assert [row["symbol"] for row in trades()] == ["SBIN"]
    # What it waited for is the reason, not that time passed.
    said = "INFY not traded: the most trades you allow are already open."
    assert any(said in text for text in words())


def test_a_signal_is_traded_when_its_price_comes_a_moment_later(world):
    run_id = start(world, plain())
    price = world.prices.pop(("SBIN", "NSE"))
    world.signal(run_id, BUY, 100)
    world.step()
    assert trades() == []
    assert not any("not traded" in text for text in words())
    world.prices["SBIN", "NSE"] = price
    world.step()
    world.step()
    assert [row["status"] for row in trades()] == ["open"]


def test_a_signal_whose_price_never_comes_is_given_up_with_its_reason(world):
    run_id = start(world, plain())
    world.prices.clear()
    world.signal(run_id, BUY, 100)
    world.step()
    world.step(301)
    world.price(100)
    for _ in range(3):
        world.step()
    assert trades() == []
    said = [text for text in words() if "not traded" in text]
    assert said == ["Buy signal in SBIN not traded: no live price came for it."]


def test_one_missed_price_is_no_alert_and_a_lasting_one_is(world):
    begin(world, plain())
    price = world.prices.pop(("SBIN", "NSE"))
    world.step()
    world.prices["SBIN", "NSE"] = price
    world.step()
    assert world.alerts == [] and trades()[0]["note"] == ""
    # The time without a price is counted afresh.
    world.prices.clear()
    world.step(28)
    world.step(28)
    assert world.alerts == []
    world.step(3)
    world.step()
    assert len(world.alerts) == 1 and "no live price for SBIN" in world.alerts[0]
    assert "no live price" in trades()[0]["note"]
    world.price(100)
    world.step()
    assert trades()[0]["note"] == ""


def test_a_trade_whose_charges_take_too_much_is_not_opened(world):
    setup = plain()
    # 100 shares at Rs 100 make Rs 200 at the target.
    setup["quantity"]["most_charges_pct"] = 1
    run_id = start(world, setup)
    world.signal(run_id, BUY, 100)
    world.step()
    assert trades() == [] and world.sent() == []
    assert any("charges would take more of its target" in text for text in words())
    setup["quantity"]["most_charges_pct"] = 100
    begin(world, setup)


def test_a_looser_limit_waits_for_the_next_day_and_a_tighter_one_does_not(world):
    from database import trade_setups_db

    setup = plain()
    setup["limits"]["stops"].update(on=True, count=1)
    run_id = start(world, setup)
    lose(world, run_id)
    run = store.get_run(run_id)
    assert run is not None

    def save(count: int) -> None:
        setup["limits"]["stops"]["count"] = count
        at = world.now.replace(tzinfo=None)
        trade_setups_db.save_setup(USER, "stock", run["name"], setup, at, run["setup_id"])

    save(5)
    lose(world, run_id)
    assert len(trades()) == 1
    limits = store.get_run(run_id)
    assert limits is not None and limits["limits"]["stops"] == 1


def test_the_days_loss_counts_open_trades_and_closes_them(world):
    setup = plain()
    setup["limits"]["loss"]["rupees"] = 50
    setup["limits"]["loss"]["at_limit"] = "close"
    run_id = begin(world, setup)
    world.price(99.4)
    for _ in range(3):
        world.step()
    assert trades()[0]["exit_reason"] == "day_limit"
    assert state_of(run_id)["ended"] == "loss"


def test_one_limit_covers_every_setup(world):
    first = begin(world)
    settings.save(USER, {**settings.START, "total_loss": 100}, world.now.date())
    lose(world, first, 98.5)
    second = start(world, plain())
    settings.save(USER, {**settings.START, "total_loss": 100}, world.now.date())
    lose(world, second)
    assert state_of(second)["ended"] == "total"


@pytest.mark.parametrize(("limit", "ended"), [(152, "total"), (153, None)])
def test_the_limit_for_all_is_reached_at_its_exact_amount(world, limit, ended):
    """One trade loses 150 and pays 1 on each side."""
    run_id = start(world, plain())
    settings.save(USER, {**settings.START, "total_loss": limit}, world.now.date())
    lose(world, run_id, 98.5)
    world.step()
    assert state_of(run_id)["ended"] == ended


def test_a_looser_limit_for_all_waits_for_the_next_day(world):
    today = world.now.date()
    settings.save(USER, {**settings.START, "total_loss": 100}, today)
    settings.save(USER, {**settings.START, "total_loss": 900}, today)
    assert settings.total_limit(USER, today) == 100
    assert settings.total_limit(USER, today + timedelta(days=1)) == 900
    settings.save(USER, {**settings.START, "total_loss": 50}, today)
    assert settings.total_limit(USER, today) == 50


def test_a_stocks_own_values_are_used_for_the_day(world):
    run_id = start(world, plain())
    store.save_override(
        USER,
        world.now.date(),
        "SBIN",
        {"stop_pct": 3, "target_pct": None, "quantity": 7},
    )
    world.signal(run_id, BUY, 100)
    world.step()
    world.step()
    assert trades()[0]["held"] == 7
    assert trades()[0]["state"]["risk"]["stop_price"] == pytest.approx(97)


def test_a_date_to_skip_is_not_read_for_signals(world):
    setup = plain()
    run = {"kind": "stock"}
    closed = world.now.replace(minute=5, second=4)
    assert signals._due(run, setup, closed)
    setup["times"]["skip_dates"] = "2026-12-24"
    assert not signals._due(run, setup, closed)
    assert signals._due(run, setup, closed + timedelta(days=1))
